"""Isolated prototype: identity of reachable emitted code, never a RAM suffix."""
from pathlib import Path
from collections import deque
import hashlib
import json
import re

FORMAT = "phantom-emission-identity-v3"
REGISTRY = "phantom-entry-guards-v3"
FILENAME = "emission-identity-v3.json"
GATE_POLICY = "checked-continuation-and-dispatch-call-v2"


def dispatcher_gates(code, significant, relocatable=True):
    """Route actual C call tokens, preserving guaranteed tail-call statements.

    This runs after the existing huge-function musttail transformation. Public
    entry wrappers call impl_, not func_, and retain their existing ABI.
    """
    tokens=list(significant(code));changes=[]
    for index,token in enumerate(tokens):
        match=re.fullmatch(r"func_([0-9A-Fa-f]{8})",token.group())
        if not match or [t.group() for t in tokens[index+1:index+5]] != ["(","cpu",")",";"]:
            continue
        first=token.start();last=tokens[index+4].end()
        target="0x"+match[1].upper()+"u"+(" + sh4_reloc" if relocatable else "")
        prefix=code[:first]
        tail=re.search(r"__attribute__\s*\(\(musttail\)\)\s+return\s*$",prefix)
        if tail:
            first=tail.start()
            action=("void (*phantom_tail)(SH4CPU*) = phantom_checked_native_tail(cpu); "
                    "__attribute__((musttail)) return phantom_tail(cpu);")
        else:
            action="sh4_call_indirect(cpu);"
        changes.append((first,last,"{ cpu->pc = "+target+"; "+action+" }"))
    for first,last,value in reversed(changes):
        code=code[:first]+value+code[last:]
    return code


def add_checked_tail_resolver(text):
    """Share the actual dispatcher's selection, but never execute its callee.

    Keeping the original nonterminal envelope out of terminal chains avoids
    native stack growth. Resolver failures are already handled and return a
    no-op target, so the generated gate can preserve its one musttail path.
    """
    if 'void (*phantom_checked_native_tail(SH4CPU *cpu))' in text:
        return text
    first=text.index('void sh4_call_indirect(SH4CPU *cpu) {\n')
    begin=text.index('    if (sh4_handle_instruction_exception(cpu)) return;',first)
    end=text.index('#ifdef DCRECOMP_ABI_CHECK\n    /* SH-4 keeps',begin)
    selection=text[begin:end]
    if selection.count('return;')!=3:
        raise ValueError('Unexpected dispatcher early-return contract')
    selection=selection.replace('return;','return phantom_native_handled;')
    miss=text.index('    else {\n        phantom_unresolved(cpu);',end)
    stop=text.index('    sh4_reloc = outer_reloc;\n',miss)
    missing=text[miss+len('    else {\n'):stop]
    if not missing.endswith('    }\n'):
        raise ValueError('Unexpected dispatcher missing-target contract')
    missing=missing[:-len('    }\n')]
    return text+'''\n/* A terminal gate keeps no dispatcher frame around its callee. */
static void phantom_native_handled(SH4CPU *cpu) {(void)cpu;}
void (*phantom_checked_native_tail(SH4CPU *cpu))(SH4CPU*) {
'''+selection+'    if (!fn) {\n'+missing+'''        sh4_reloc = outer_reloc;
        return phantom_native_handled;
    }
    return fn;
}
'''


class EmissionLines(list):
    def __init__(self, capture):
        super().__init__()
        self.capture = capture
        self.origins = []

    def append(self, line):
        self.origins.append(self.capture.current)
        super().append(line)


class Node:
    """Ce qu'une instruction émise lit, appelle et atteint. Un programme de 8 Mo
    en a quatre millions, presque toutes avec une seule lecture et aucun appel :
    quatre ensembles et un dictionnaire chacune demandaient 9,5 Go."""
    __slots__ = ('reads', 'next', 'calls', 'continuations', 'code')

    def __init__(self, pc):
        self.reads, self.next = (), (pc + 2,)
        self.calls = self.continuations = self.code = ()

    def add(self, field, values):
        """Ajoute sans doublon."""
        known = getattr(self, field)
        for value in values:
            if value not in known:
                known += (value,)
        setattr(self, field, known)


class Capture:
    def __init__(self, compiler, owner, entries):
        self.compiler = compiler
        self.owner = owner
        self.entries = sorted(set(entries))
        self.current = None
        self.nodes = {}

    def start(self, pc):
        self.current = pc
        if pc not in self.nodes:
            self.nodes[pc] = Node(pc)

    def read(self, address, size):
        if self.current is None:
            return
        offset = address - self.compiler.base
        if offset < 0 or offset + size > self.compiler.size:
            raise ValueError("An emitted identity read is outside its source image")
        self.nodes[self.current].add('reads', ((address, size),))

    def flow(self, *successors):
        self.nodes[self.current].next = tuple(dict.fromkeys(successors))

    def finish(self, lines, origins, significant):
        for line, origin in zip(lines, origins):
            if origin is None:
                continue
            meaningful = " ".join(token.group() for token in significant(line))
            fallthrough = "fall-through" in line and re.fullmatch(
                r"\s*func_([0-9A-Fa-f]{8})\(cpu\); /\* fall-through \*/", line,
            )
            # The emitter can append this line after an already terminal RTS
            # or BRA. Such unreachable text is not an executable dependency.
            if fallthrough and not self.nodes[origin].next:
                continue
            calls = "func_" in meaningful and re.findall(
                r"\bfunc_([0-9A-Fa-f]{8})\s*\(\s*cpu\s*\)", meaningful)
            if calls:
                self.nodes[origin].add('calls', [int(address, 16) for address in calls])
            # Capture runs before musttail and dispatcher_gates. A direct
            # terminal transfer continues this guest routine, possibly after
            # its prologue has already changed SP. Prove its complete closure
            # before selecting the prefix, not only after executing it. Real
            # subroutine calls keep their separate dispatcher validation.
            continuations = re.findall(
                r"\bfunc_([0-9A-Fa-f]{8})\s*\(\s*cpu\s*\)\s*;\s*return\s*;",
                meaningful,
            ) if calls else []
            if fallthrough:
                continuations.append(fallthrough[1])
            if continuations:
                self.nodes[origin].add('continuations', [int(address, 16) for address in continuations])
            # A label introduced only by an unreachable data word is not an
            # implementation effect. Its actual incoming edges are in the CFG.
            if not (meaningful.startswith("L_") and re.fullmatch(
                    r"L_(?:AFTER_SLOT_)?[0-9A-Fa-f]{8}\s*:\s*;", meaningful)):
                self.nodes[origin].code += (meaningful,)
        reached, pending = set(), list(self.entries)
        while pending:
            pc = pending.pop()
            if pc in reached or pc not in self.nodes:
                continue
            reached.add(pc)
            pending.extend(self.nodes[pc].next)
        intervals = sorted({span for pc in reached for span in self.nodes[pc].reads})
        merged = []
        for address, size in intervals:
            if merged and address <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], address + size)
            else:
                merged.append([address, address + size])
        contract = [
            [pc, sorted(self.nodes[pc].next), self.nodes[pc].code]
            for pc in sorted(reached)
        ]
        # Form a shared CFG once. Entry roots split linear chains, rather than
        # each entry materializing its suffix/reachable closure in Python.
        successors={pc:sorted(x for x in self.nodes[pc].next if x in reached) for pc in reached}
        predecessors={pc:[] for pc in reached}
        for pc,targets in successors.items():
            for target in targets:predecessors[target].append(pc)
        leaders=set(self.entries)
        leaders.update(pc for pc in reached if len(predecessors[pc])!=1)
        leaders.update(target for pc,targets in successors.items() if len(targets)!=1 for target in targets)
        assigned={};groups=[]
        for first in sorted(leaders)+sorted(reached-leaders):
            if first in assigned:continue
            group=[];pc=first
            while pc not in assigned:
                assigned[pc]=first;group.append(pc)
                targets=successors[pc]
                if len(targets)!=1 or targets[0] in leaders:break
                pc=targets[0]
            groups.append((first,group))
        blocks=[]
        for first,group in groups:
            spans=sorted({span for pc in group for span in self.nodes[pc].reads})
            ranges=[]
            for address,size in spans:
                if ranges and address<=ranges[-1][1]:ranges[-1][1]=max(ranges[-1][1],address+size)
                else:ranges.append([address,address+size])
            local=[[pc,self.nodes[pc].code] for pc in group]
            blocks.append(dict(address=first,samples=[[a,b-a] for a,b in ranges],
                successors=sorted({assigned[target] for pc in group for target in successors[pc]
                                   if assigned[target]!=first or target==first}),
                calls=sorted({target for pc in group for target in self.nodes[pc].calls}),
                continuations=sorted({target for pc in group for target in self.nodes[pc].continuations}),
                implementation=hashlib.sha256(json.dumps(local,separators=(',',':')).encode()).hexdigest()))
        return {
            "owner": self.owner,
            "entries": self.entries,
            "samples": [[first, last - first] for first, last in merged],
            "calls": sorted({target for pc in reached for target in self.nodes[pc].calls}),
            "continuations": sorted({target for pc in reached for target in self.nodes[pc].continuations}),
            "implementation": hashlib.sha256(json.dumps(contract, separators=(",", ":")).encode()).hexdigest(),
            "reachable_instructions": len(reached),
            "gate_policy": GATE_POLICY if self.compiler.guarded_native_calls else None,
            "gate_relocatable": bool(self.compiler.relocatable_code),
            "blocks":blocks,
            "instructions":[[pc,sorted(self.nodes[pc].reads),successors[pc],
                sorted(self.nodes[pc].calls),hashlib.sha256(json.dumps(
                    self.nodes[pc].code,separators=(',',':')).encode()).hexdigest(),
                sorted(self.nodes[pc].continuations)] for pc in sorted(reached)],
        }


def owner_text(proof):
    """La preuve d'une fonction, comme export_metadata l'écrit."""
    return json.dumps(proof, sort_keys=True, separators=(",", ":"))


def export_metadata(compiler, output_dir, texts=None):
    """texts : preuves déjà écrites (owner_text), dans l'ordre des adresses."""
    if texts is None:
        texts = [owner_text(compiler.emission_identities[key]) for key in sorted(compiler.emission_identities)]
    data = {
        "format": FORMAT,
        "source_base": compiler.base,
        "source_size": compiler.size,
        "source_sha256": hashlib.sha256(compiler.data).hexdigest(),
        "owners": [],
    }
    path = Path(output_dir) / FILENAME
    path.parent.mkdir(parents=True, exist_ok=True)
    before, after = json.dumps(data, sort_keys=True, separators=(",", ":")).split('"owners":[]')
    text = "".join((before, '"owners":[', ",".join(texts), "]", after))
    if not path.exists() or path.read_text(encoding="utf-8") != text:
        path.write_text(text, encoding="utf-8")


def registry_from_metadata(metadata, data, prefix):
    if (metadata.get("format") != FORMAT or metadata["source_size"] != len(data)
            or metadata["source_sha256"] != hashlib.sha256(data).hexdigest()):
        raise ValueError("Emission metadata does not identify this exact source image")
    base = metadata["source_base"]
    entry_owner = {}
    for owner in metadata["owners"]:
        if not owner["samples"] or not owner["reachable_instructions"]:
            raise ValueError("An emitted body needs a nonempty instruction proof")
        for address in owner["entries"]:
            if address in entry_owner:
                raise ValueError("One emitted entry has two parents")
            entry_owner[address] = owner["owner"]
    guards, entries = {}, []
    for owner in metadata["owners"]:
        owner_key = prefix + ":" + f'{owner["owner"]:08X}'
        policy=owner.get("gate_policy")
        if policy not in (None,GATE_POLICY):
            raise ValueError("Unknown emitted native-call gate policy")
        if policy==GATE_POLICY and not isinstance(owner.get("gate_relocatable"),bool):
            raise ValueError("A dispatcher gate must identify its address mode")
        block_addresses={block['address'] for block in owner['blocks']}
        if not set(owner['entries'])<=block_addresses:raise ValueError('Entry has no emitted basic block')
        for block in owner['blocks']:
            key=prefix+':'+f"{block['address']:08X}"
            samples=[]
            for address,size in block['samples']:
                offset=address-base
                if offset<0 or size<=0 or offset+size>len(data):raise ValueError('Invalid emitted byte range')
                samples.append([address,data[offset:offset+size].hex()])
            if not samples:raise ValueError('A basic block needs an instruction proof')
            dependencies=[prefix+':'+f'{target:08X}' for target in block['successors']]
            missing=[]
            if any(target not in block_addresses for target in block['successors']):
                raise ValueError('A CFG edge has no emitted target')
            if policy==GATE_POLICY and not isinstance(block.get('continuations'),list):
                raise ValueError('A gated block must identify its direct continuations')
            for callee in (block['continuations'] if policy==GATE_POLICY else block['calls']):
                if callee in entry_owner:dependencies.append(prefix+':'+f'{callee:08X}')
                else:missing.append(callee)
            guards[key]=dict(owner=owner_key,base=block['address'],samples=samples,
                dependencies=sorted(set(dependencies)),missing=missing,
                implementation=block['implementation']+':'+str(policy)+':'+str(owner.get('gate_relocatable')),
                legacy=False,relocatable=bool(owner.get('gate_relocatable')))
        for address in owner["entries"]:
            entries.append(dict(address=address, name=prefix + f"_func_{address:08X}",
                                guard=prefix+':'+f'{address:08X}'))
    contracts=_canonical_entry_contracts(metadata,data)
    for entry in entries:entry['contract']=contracts[entry['address']]
    return {"format": REGISTRY, "guards": guards, "entries": entries}


def _canonical_entry_contracts(metadata,data):
    """Instruction SCC/DAG identity independent of entry-induced block cuts."""
    base=metadata['source_base'];owners={owner['owner']:owner for owner in metadata['owners']}
    entries={address:owner['owner'] for owner in owners.values() for address in owner['entries']}
    records={(owner['owner'],row[0]):row for owner in owners.values() for row in owner['instructions']}
    keys=sorted(records);indices={key:i for i,key in enumerate(keys)}
    graph=[];local=[]
    for key in keys:
        owner=owners[key[0]];pc,reads,successors,calls,implementation,*continuations=records[key]
        edges=[(key[0],target) for target in successors]
        missing=[]
        if owner.get('gate_policy')==GATE_POLICY:
            if len(continuations)!=1 or not isinstance(continuations[0],list):
                raise ValueError('A gated instruction must identify its direct continuations')
            dependencies=continuations[0]
        else:
            dependencies=calls
        for callee in dependencies:
            if callee in entries:edges.append((entries[callee],callee))
            else:missing.append(callee)
        if any(edge not in indices for edge in edges):raise ValueError('Canonical instruction edge is missing')
        graph.append(sorted({indices[edge] for edge in edges}))
        samples=[]
        for address,size in reads:
            offset=address-base
            if offset<0 or size<=0 or offset+size>len(data):raise ValueError('Invalid canonical instruction range')
            samples.append([address,data[offset:offset+size].hex()])
        local.append([pc,samples,implementation,owner.get('gate_policy'),owner.get('gate_relocatable'),missing])
    component,members=components_of(graph)
    edges=[sorted({component[target] for node in group for target in graph[node] if component[target]!=number})
           for number,group in enumerate(members)]
    remaining=[len(row) for row in edges];parents=[[] for _ in edges];hashes=[None]*len(edges)
    for number,deps in enumerate(edges):
        for dep in deps:parents[dep].append(number)
    pending=deque(number for number,count in enumerate(remaining) if not count)
    while pending:
        number=pending.popleft()
        payload=[[local[node],sorted(local[target][0] for target in graph[node] if component[target]==number)]
                 for node in members[number]]
        hashes[number]=hashlib.sha256(json.dumps([sorted(payload,key=lambda row:json.dumps(row)),
            sorted(hashes[dep] for dep in edges[number])],separators=(',',':')).encode()).hexdigest()
        for parent in parents[number]:
            remaining[parent]-=1
            if not remaining[parent]:pending.append(parent)
    return {address:hashes[component[indices[(owner,address)]]]+':'+str(address) for address,owner in entries.items()}


def _legacy_guard(address, signature, mask):
    if len(signature) != len(mask) or not any(mask) or any(m not in (0, 255) for m in mask):
        raise ValueError("Invalid legacy signature mask")
    samples, index = [], 0
    while index < len(mask):
        if not mask[index]:
            index += 1
            continue
        end = index + 1
        while end < len(mask) and mask[end]:
            end += 1
        samples.append([address + index, signature[index:end].hex()])
        index = end
    return dict(base=address, samples=samples, dependencies=[], missing=[],
                implementation="legacy", legacy=True)


def components_of(graph):
    """Iterative Kosaraju: recursion depth cannot depend on the guest program."""
    visited, order = set(), []
    for first in range(len(graph)):
        if first in visited:
            continue
        stack = [(first, False)]
        while stack:
            node, expanded = stack.pop()
            if expanded:
                order.append(node)
            elif node not in visited:
                visited.add(node)
                stack.append((node, True))
                stack.extend((other, False) for other in reversed(graph[node]) if other not in visited)
    reverse = [[] for _ in graph]
    for node, edges in enumerate(graph):
        for other in edges:
            reverse[other].append(node)
    component, members = {}, []
    for first in reversed(order):
        if first in component:
            continue
        number = len(members)
        pending, group = [first], []
        component[first] = number
        while pending:
            node = pending.pop()
            group.append(node)
            for other in reverse[node]:
                if other not in component:
                    component[other] = number
                    pending.append(other)
        members.append(sorted(group))
    return component, members


def table_source(entries, registry=None, layouts=()):
    guards = dict((registry or {}).get("guards", {}))
    normalized = []
    for index, entry in enumerate(entries):
        if isinstance(entry, dict):
            if entry["guard"] not in guards:
                raise ValueError("Missing complete parent guard")
            normalized.append(dict(entry))
        else:
            if len(entry) not in (3,4):
                raise ValueError("A legacy learned entry needs exactly three or four fields")
            address, name, signature, *tail = entry
            mask = tail[0] if tail else b"\xff" * len(signature)
            key = "legacy:" + str(index)
            guards[key] = _legacy_guard(address, signature, mask)
            normalized.append(dict(address=address, name=name, guard=key))
    normalized.sort(key=lambda e: (e["address"], e["name"]))
    # A cached registry is evidence only for owners emitted in this build.
    # In particular, a removed parent cannot survive as a dependency solely
    # because a guards-*.json file remained in a reused stage.
    active = {entry["guard"] for entry in normalized}
    owners={guards[key].get('owner',key) for key in active}
    available={key:value for key,value in guards.items() if value.get('owner',key) in owners}
    reached=set();pending=list(active)
    while pending:
        key=pending.pop()
        if key in reached or key not in available:continue
        reached.add(key);pending.extend(available[key]['dependencies'])
    guards={key:available[key] for key in reached}
    kinds = {}
    for entry in normalized:
        kinds.setdefault(entry["address"], set()).add(guards[entry["guard"]]["legacy"])
    if any(len(values) > 1 for values in kinds.values()):
        raise ValueError("A physical entry cannot mix complete and legacy identity proofs")
    keys = sorted(guards)
    indices = {key: i for i, key in enumerate(keys)}
    graph, invalid = [], []
    for key in keys:
        guard = guards[key]
        dependencies = guard["dependencies"]
        missing = bool(guard["missing"]) or any(dep not in indices for dep in dependencies)
        graph.append(sorted({indices[dep] for dep in dependencies if dep in indices}))
        invalid.append(missing)
    component, members = components_of(graph)
    edges = [sorted({component[other] for node in group for other in graph[node]
                     if component[other] != number}) for number, group in enumerate(members)]
    # Hash a normalized proof DAG, including direct native callees. Namespaces
    # may differ, but complete emitted semantics and source bytes must agree.
    contracts = [None] * len(members)
    outgoing = [len(row) for row in edges]
    incoming = [[] for _ in members]
    for node, deps in enumerate(edges):
        for dep in deps:
            incoming[dep].append(node)
    ready = deque(i for i, count in enumerate(outgoing) if not count)
    while ready:
        number = ready.popleft()
        local = []
        for node in members[number]:
            guard = guards[keys[node]]
            local.append([guard["base"], guard["samples"], guard["implementation"], invalid[node],
                          sorted(guards[keys[other]]["base"] for other in graph[node]
                                 if component[other] == number)])
        contracts[number] = hashlib.sha256(json.dumps(
            [sorted(local, key=lambda x: json.dumps(x)), sorted(contracts[i] for i in edges[number])],
            separators=(",", ":")).encode()).hexdigest()
        for parent in incoming[number]:
            outgoing[parent] -= 1
            if not outgoing[parent]:
                ready.append(parent)
    assert all(value is not None for value in contracts)
    blob = bytearray()
    pool, samples, guard_rows = {}, [], []
    for key in keys:
        guard = guards[key]
        first = len(samples)
        bad = bool(invalid[indices[key]])
        for address, encoded in guard["samples"]:
            data = bytes.fromhex(encoded)
            physical = address & 0x1fffffff
            offset = physical - 0x0c000000
            if not 0 <= offset < 0x1000000 or len(data) > 0x1000000 - offset:
                bad = True
            if data not in pool:
                pool[data] = len(blob)
                blob.extend(data)
            samples.append((max(0, offset), pool[data], len(data)))
        guard_rows.append((first, len(samples) - first, int(bad)))
    component_members, component_edges, component_rows = [], [], []
    for group, deps in zip(members, edges):
        component_rows.append((len(component_members), len(group), len(component_edges), len(deps)))
        component_members.extend(group)
        component_edges.extend(deps)
    equivalent, rows = {}, []
    for entry in normalized:
        node = indices[entry["guard"]]
        contract = entry.get('contract',contracts[component[node]] + ":" + str(entry["address"]))
        identity = equivalent.setdefault(contract, len(equivalent))
        rows.append((entry["address"], entry["name"], component[node], identity,
                     int(guards[entry["guard"]]["legacy"])))
    # A DLL may be loaded at a different VA, not just another physical page
    # or 32 MiB process slot. Only explicitly virtual, relocatable V3 entries
    # are eligible. A short signature is an index, never an identity proof.
    relocated = []
    for index, entry in enumerate(normalized):
        guard = guards[entry['guard']]
        if (entry.get('virtual_block') is not True or guard['legacy']
                or guard.get('relocatable') is not True):
            continue
        for address, encoded in guard['samples']:
            data = bytes.fromhex(encoded)
            offset = entry['address'] - address
            if not 0 <= offset < len(data):
                continue
            prefix = data[offset:offset + 8]
            if len(prefix) < 2:
                break
            signature = 14695981039346656037
            for byte in prefix:
                signature = ((signature ^ byte) * 1099511628211) & 0xFFFFFFFFFFFFFFFF
            relocated.append((len(prefix), signature, index))
            break
    def array(name, kind, values, fields):
        body = ",\n".join("    {" + ",".join(str(v) + "u" for v in row) + "}" for row in values)
        return f"static const {kind} {name}[]={{\n{body}" + (",\n" if body else "") + \
               "    {" + ",".join("0" for _ in range(fields)) + "}\n};\n"
    text = '''/* Per-entry reachable identities; format phantom-entry-guards-v3. */
#include "recompiler/sh4_cpu.h"
#include "recompiler/sh4_guard_memo.h"
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
typedef struct {uint32_t ram,bytes,length;} GuardSample;
typedef struct {uint32_t first,count,invalid;} ParentGuard;
typedef struct {uint32_t first,count,dep_first,dep_count;} GuardComponent;
typedef struct {uint32_t address;void(*fn)(SH4CPU*);uint32_t component,identity,legacy;} GuardEntry;
'''
    text += "".join(f'void {name}(SH4CPU*);\n' for name in sorted({row[1] for row in rows}))
    text += "static const unsigned char guard_bytes[]={" + (",".join(map(str, blob)) or "0") + "};\n"
    text += array("guard_samples", "GuardSample", samples, 3)
    text += array("parent_guards", "ParentGuard", guard_rows, 3)
    text += array("guard_components", "GuardComponent", component_rows, 4)
    text += "static const uint32_t component_members[]={" + (",".join(str(i)+"u" for i in component_members) or "0") + "};\n"
    text += "static const uint32_t component_edges[]={" + (",".join(str(i)+"u" for i in component_edges) or "0") + "};\n"
    text += "static const GuardEntry guard_entries[]={\n" + "".join(
        f"    {{0x{addr:08X}u,{name},{comp}u,{ident}u,{legacy}u}},\n"
        for addr, name, comp, ident, legacy in rows) + "    {0,0,0,0,0}\n};\n"
    text += f"#define ENTRY_COUNT {len(rows)}u\n#define LEARNED_COUNT {len(rows)}\n#define COMPONENT_COUNT {len(members)}u\n"
    text += f"#define COMPLETE_GUARDS {int(any(not guard['legacy'] for guard in guards.values()))}\n"
    text += r'''
#ifdef _MSC_VER
#define GUARD_TLS __declspec(thread)
#else
#define GUARD_TLS _Thread_local
#endif
#if COMPLETE_GUARDS
/* A page absent from the TLB is looked up in the guest OS page table, read
 * without side effects (sh4_cpu.c sh4_mmu_walk_hook; Windows CE walker in
 * pal-prototype/generic_main.c). Weak: without a walker, an unknown page
 * still rejects the guard. */
#if defined(__GNUC__) || defined(__clang__)
extern int (*sh4_mmu_walk_hook)(SH4CPU*,uint32_t,uint32_t*) __attribute__((weak));
#define GUARD_WALK_HOOK (&sh4_mmu_walk_hook?sh4_mmu_walk_hook:0)
#else
#define GUARD_WALK_HOOK 0
#endif
#endif
/* Scratch marks only. A successful proof is reused only by the dispatcher
 * (recompiler/sh4_guard_memo.h), while none of its pages moved or was
 * written; here every byte is compared, after its page was declared. */
static GUARD_TLS uint32_t *guard_stack,*guard_seen,guard_epoch;
static GUARD_TLS uint64_t guard_compared;
uint64_t phantom_identity_compared_bytes(void){return guard_compared;}
typedef struct {
#if COMPLETE_GUARDS
    SH4CPU shadow;
    /* Translation-only scratch, valid for this immutable CPU snapshot.
     * Byte comparisons remain fresh for every segment and invocation. */
    uint32_t page_valid,page_virtual[32],page_physical[32];
    int cache_enabled;
#endif
    uint32_t translated,live;int virtual_map;
} GuardMemory;
static void guard_memory_init(GuardMemory *memory,SH4CPU *cpu,uint32_t translated,uint32_t live) {
    memory->translated=translated;memory->live=live;memory->virtual_map=0;
    /* The MMU lookup updates URC. A shadow preserves the real guest state and
     * raw translation returns failures instead of invoking exception hooks. */
#if COMPLETE_GUARDS
    static int cache_enabled=-1;
    if(cache_enabled<0)cache_enabled=getenv("PHANTOM_GUARD_LOCAL_PAGES_DISABLE")==NULL;
    memory->cache_enabled=cache_enabled;
    memory->virtual_map=!!(cpu->mmucr&1u);
    memory->page_valid=0;
    if(memory->virtual_map)memory->shadow=*cpu;
#endif
}
static const unsigned char *guard_current(SH4CPU *cpu,GuardMemory *memory,
        const GuardSample *sample,uint32_t cursor,uint32_t *length) {
    uint32_t physical,proof_virtual=0;
    *length=sample->length-cursor;
#if COMPLETE_GUARDS
    if(memory->virtual_map) {
        uint32_t virtual_address=cpu->pc+(sample->ram+0x8c000000u-memory->translated)+cursor;
        uint32_t page=virtual_address&~1023u,index=(virtual_address>>10)&31u,bit=1u<<index;
        proof_virtual=virtual_address;
        if(memory->cache_enabled&&(memory->page_valid&bit)&&memory->page_virtual[index]==page) {
            physical=memory->page_physical[index]|(virtual_address&1023u);
            /* A future walker may inspect the shadow. Preserve the raw
             * lookup's URC advance, except for AT-off and P1/P2 bypasses. */
            if((memory->shadow.mmucr&1u)&&!(virtual_address>=0x80000000u&&virtual_address<0xc0000000u)) {
                unsigned urc=(((memory->shadow.mmucr>>10)&63u)+1u)&63u;
                if(urc==((memory->shadow.mmucr>>18)&63u))urc=0;
                memory->shadow.mmucr=(memory->shadow.mmucr&~0xfc00u)|(urc<<10);
            }
        }
        else if(sh4_mmu_translate(&memory->shadow,virtual_address,SH4_MMU_INSTRUCTION,&physical)!=SH4_MMU_OK) {
            /* A walker may inspect changing page tables. Never memoize its
             * results or failures, and discard raw hits before invoking it. */
            memory->page_valid=0;
            int (*walk)(SH4CPU*,uint32_t,uint32_t*)=GUARD_WALK_HOOK;
            if(!walk||!walk(&memory->shadow,virtual_address,&physical))return NULL;
        } else if(memory->cache_enabled) {
            memory->page_virtual[index]=page;
            memory->page_physical[index]=physical&~1023u;
            memory->page_valid|=bit;
        }
        uint32_t page_left=1024u-(virtual_address&1023u);
        if(*length>page_left)*length=page_left;
    } else
#endif
    physical=(sample->ram+0x8c000000u+memory->live-memory->translated+cursor)&0x1fffffffu;
    if(physical<0x0c000000u||physical>=0x0d000000u)return NULL;
    uint32_t offset=physical-0x0c000000u;
    if(offset>cpu->ram_size||*length>cpu->ram_size-offset)return NULL;
    if(sh4_proof_bytes)sh4_proof_bytes(memory->virtual_map,proof_virtual,offset,*length);
    return cpu->ram+offset;
}
static int begin_guard_walk(void) {
    if (!guard_stack) {
        uint32_t *stack=malloc((COMPONENT_COUNT?COMPONENT_COUNT:1u)*sizeof(uint32_t));
        uint32_t *seen=calloc((COMPONENT_COUNT?COMPONENT_COUNT:1u),sizeof(uint32_t));
        if(!stack||!seen){free(stack);free(seen);return 0;}
        guard_stack=stack;guard_seen=seen;
    }
    if(!++guard_epoch){memset(guard_seen,0,COMPONENT_COUNT*sizeof(uint32_t));guard_epoch=1;}
    return 1;
}
static int complete_guard(SH4CPU *cpu,uint32_t root,GuardMemory *memory) {
    if(!begin_guard_walk())return 0;
    if(sh4_proof_start)sh4_proof_start();
    uint32_t count=0;guard_stack[count++]=root;guard_seen[root]=guard_epoch;
    while(count) {
        const GuardComponent *component=&guard_components[guard_stack[--count]];
        for(uint32_t i=component->first;i<component->first+component->count;i++) {
            const ParentGuard *guard=&parent_guards[component_members[i]];
            if(guard->invalid)return 0;
            for(uint32_t j=guard->first;j<guard->first+guard->count;j++) {
                const GuardSample *sample=&guard_samples[j];
                for(uint32_t cursor=0;cursor<sample->length;) {
                    uint32_t length;
                    const unsigned char *current=guard_current(cpu,memory,sample,cursor,&length);
                    if(!current)return 0;
                    guard_compared+=length;
                    if(memcmp(current,guard_bytes+sample->bytes+cursor,length))return 0;
                    cursor+=length;
                }
            }
        }
        for(uint32_t i=component->dep_first;i<component->dep_first+component->dep_count;i++) {
            uint32_t dep=component_edges[i];
            if(guard_seen[dep]!=guard_epoch){guard_seen[dep]=guard_epoch;guard_stack[count++]=dep;}
        }
    }
    return 1;
}
void (*phantom_learned_function(SH4CPU *cpu,uint32_t address))(SH4CPU*) {
    if(!cpu||!cpu->ram)return 0;
    uint32_t physical=address&0x1fffffffu;
    if(physical<0x0c000000u||physical>=0x0d000000u)return 0;
    uint32_t lo=0,hi=ENTRY_COUNT;
    while(lo<hi){uint32_t mid=lo+(hi-lo)/2;if(guard_entries[mid].address<address)lo=mid+1;else hi=mid;}
    /* A complete guard proves its translation against every byte that
     * translation runs; the rest goes back through the dispatcher and its own
     * guards. Any candidate whose guard passes is therefore faithful to the
     * code now in memory, and the first one in table order is taken. Refusing
     * when two different proofs both passed left Sega Rally 2 stuck on an
     * unresolved call that was already learned (0x8CC17874: the same page seen
     * by two learned blocks, cut differently, 03/12/2026). */
    GuardMemory memory;guard_memory_init(&memory,cpu,address,address);
    for(uint32_t i=lo;i<ENTRY_COUNT&&guard_entries[i].address==address;i++) {
        const GuardEntry *entry=&guard_entries[i];
        if(complete_guard(cpu,entry->component,&memory))return entry->fn;
    }
    return 0;
}
/* Recorder key only. It never selects or validates executable code.
 * The caller supplies the physical P1 lookup key; cpu->pc may remain virtual.
 * Unknown/legacy/unproven ranges deliberately provide no stronger identity. */
static uint64_t rejection_u32(uint64_t value,uint32_t word) {
    for(unsigned i=0;i<4;i++){value^=(word>>(i*8))&255u;value*=1099511628211ull;}
    return value;
}
static int rejection_identity_at(SH4CPU *cpu,uint32_t address,uint32_t live,uint64_t *identity) {
    if(!cpu||!cpu->ram||!identity||address<0x8c000000u||address>=0x8d000000u||live<0x8c000000u||live>=0x8d000000u)return 0;
    uint32_t lo=0,hi=ENTRY_COUNT;
    while(lo<hi){uint32_t mid=lo+(hi-lo)/2;if(guard_entries[mid].address<address)lo=mid+1;else hi=mid;}
    if(lo==ENTRY_COUNT||guard_entries[lo].address!=address)return 0;
    if(!begin_guard_walk())return 0;
    GuardMemory memory;guard_memory_init(&memory,cpu,address,live);
    uint32_t count=0;
    for(uint32_t i=lo;i<ENTRY_COUNT&&guard_entries[i].address==address;i++) {
        const GuardEntry *entry=&guard_entries[i];
        if(entry->legacy)return 0;
        if(guard_seen[entry->component]!=guard_epoch) {
            guard_seen[entry->component]=guard_epoch;guard_stack[count++]=entry->component;
        }
    }
    uint64_t value=rejection_u32(14695981039346656037ull,live);
    while(count) {
        uint32_t number=guard_stack[--count];
        const GuardComponent *component=&guard_components[number];
        value=rejection_u32(value,number);
        for(uint32_t i=component->first;i<component->first+component->count;i++) {
            uint32_t parent=component_members[i];
            const ParentGuard *guard=&parent_guards[parent];
            if(guard->invalid)return 0;
            value=rejection_u32(value,parent);
            for(uint32_t j=guard->first;j<guard->first+guard->count;j++) {
                const GuardSample *sample=&guard_samples[j];
                value=rejection_u32(rejection_u32(value,sample->ram),sample->length);
                for(uint32_t cursor=0;cursor<sample->length;) {
                    uint32_t length;
                    const unsigned char *current=guard_current(cpu,&memory,sample,cursor,&length);
                    if(!current)return 0;
                    for(uint32_t k=0;k<length;k++){value^=current[k];value*=1099511628211ull;}
                    cursor+=length;
                }
            }
        }
        for(uint32_t i=component->dep_first;i<component->dep_first+component->dep_count;i++) {
            uint32_t dep=component_edges[i];
            if(guard_seen[dep]!=guard_epoch){guard_seen[dep]=guard_epoch;guard_stack[count++]=dep;}
        }
    }
    *identity=value;return 1;
}
int phantom_learned_rejection_identity(SH4CPU *cpu,uint32_t address,uint64_t *identity) {
    return rejection_identity_at(cpu,address,address,identity);
}
'''
    text += relocated_source(relocated)
    # Every learned table can be reached by a dispatcher patched for layouts.
    text += layout_source(layouts)
    stats = dict(entries=len(rows), virtual_layouts=len(set(layouts)), relocated_entries=len(relocated), parent_guards=len({guard.get('owner',key) for key,guard in guards.items()}),
                 block_guards=len(keys), components=len(members),
                 samples=len(samples), guarded_bytes=sum(len(bytes.fromhex(value)) for guard in guards.values()
                     for _, value in guard["samples"]), unique_blob_bytes=len(blob),
                 component_edges=len(component_edges), native_table_source_bytes=len(text.encode()),
                 workspace_bytes_per_thread=8*len(members),
                 unproven_native_callees={key: guards[key]["missing"] for key in keys if guards[key]["missing"]})
    return text, stats


def relocated_source(rows):
    """Index virtual DLL entries at a new VA; always recheck their V3 proof."""
    if not rows:
        return '''\nstatic void (*phantom_learned_relocated(SH4CPU *cpu,uint32_t *key))(SH4CPU*) {
    (void)cpu;(void)key;return 0;
}
'''
    rows = sorted(rows)
    lengths = sum(1 << n for n in {row[0] for row in rows})
    text = '''\ntypedef struct {uint32_t length;uint64_t signature;uint32_t entry;} RelocatedEntry;
static const RelocatedEntry relocated_entries[]={
'''
    text += ''.join(f'    {{{length}u,0x{signature:016X}ull,{entry}u}},\n'
                    for length, signature, entry in rows)
    text += '};\n' + f'#define RELOCATED_COUNT {len(rows)}u\n#define RELOCATED_LENGTHS {lengths}u\n'
    return text + r'''
/* No learned-success cache. Even an unchanged prefix must pass every emitted
 * instruction, folded literal and native dependency in complete_guard again. */
static int relocation_prefix(SH4CPU *cpu,uint32_t size,uint64_t *signature) {
    GuardMemory memory;guard_memory_init(&memory,cpu,0x8c000000u,0x8c000000u);
    GuardSample sample={0,0,size};uint64_t value=14695981039346656037ull;
    for(uint32_t cursor=0;cursor<size;) {
        uint32_t length;
        const unsigned char *current=guard_current(cpu,&memory,&sample,cursor,&length);
        if(!current)return 0;
        for(uint32_t i=0;i<length;i++){value^=current[i];value*=1099511628211ull;}
        cursor+=length;
    }
    *signature=value;return 1;
}
static void (*phantom_learned_relocated(SH4CPU *cpu,uint32_t *key))(SH4CPU*) {
    if(!cpu||!cpu->ram||!key||!(cpu->mmucr&1u)||
       (cpu->pc>=0x80000000u&&cpu->pc<0xc0000000u))return 0;
    for(uint32_t size=8u;size;size--) {
        if(!(RELOCATED_LENGTHS&(1u<<size)))continue;
        uint64_t signature;
        if(!relocation_prefix(cpu,size,&signature))continue;
        uint32_t lo=0,hi=RELOCATED_COUNT;
        while(lo<hi) {
            uint32_t mid=lo+(hi-lo)/2;const RelocatedEntry *row=&relocated_entries[mid];
            if(row->length<size||(row->length==size&&row->signature<signature))lo=mid+1;
            else hi=mid;
        }
        for(uint32_t i=lo;i<RELOCATED_COUNT;i++) {
            const RelocatedEntry *row=&relocated_entries[i];
            if(row->length!=size||row->signature!=signature)break;
            const GuardEntry *entry=&guard_entries[row->entry];
            /* PC-relative longword loads require the same alignment. */
            if(((entry->address^cpu->pc)&3u)||entry->address==*key)continue;
            GuardMemory memory;guard_memory_init(&memory,cpu,entry->address,entry->address);
            if(complete_guard(cpu,entry->component,&memory)){*key=entry->address;return entry->fn;}
        }
    }
    return 0;
}
'''


def layout_source(layouts=()):
    """Learned Windows CE layouts: (virtual start, P1 base, size) of each block
    captured through a process's pages (learn.c, apprentissage 'virtuel').

    Windows CE does not put a module's pages at the same physical place from
    one run to the next (page faults come in another order). Sega Rally 2's
    0x00099A8C was in 0x8CE7CA8C on one run, 0x8CE7AA8C on another
    (02/12/2026): code learned in one layout was then never found again. The
    guard reads every byte through the virtual address, relative to cpu->pc,
    so a translation from any layout runs once the bytes it covers match."""
    rows = []
    for virt, base, size in sorted(set(layouts)):
        if (not all(isinstance(v, int) for v in (virt, base, size)) or not 0 <= virt <= 0xFFFFFFFF
                or 0x80000000 <= virt < 0xC0000000 or not 0x8C000000 <= base < 0x8D000000
                or size <= 0 or base + size > 0x8D000000 or virt + size > 0x100000000):
            raise ValueError("Invalid learned virtual layout")
        rows.append((virt, base, size))
    text = "\n/* Learned virtual layouts: virtual start, P1 base, size. */\n"
    text += "typedef struct {uint32_t virt,base,size;} LearnedLayout;\n"
    text += "static const LearnedLayout learned_layouts[]={\n" + "".join(
        f"    {{0x{virt:08X}u,0x{base:08X}u,0x{size:X}u}},\n" for virt, base, size in rows) + "    {0,0,0}\n};\n"
    text += f"#define LAYOUT_COUNT {len(rows)}u /* the {{0,0,0}} sentinel ends the walk */\n"
    text += r'''/* The dispatcher's physical key found nothing: the same virtual address in
 * each learned layout. Only the MMU's own virtual code (P0/P3); a 32 MB
 * Windows CE process slot is the same module seen at another place. The first
 * candidate whose complete guard passes is selected; *key becomes its
 * translated address, so sh4_reloc = cpu->pc - *key. */
void (*phantom_learned_virtual(SH4CPU *cpu,uint32_t *key))(SH4CPU*) {
    if(!cpu||!key||!(cpu->mmucr&1u)||(cpu->pc>=0x80000000u&&cpu->pc<0xC0000000u))return 0;
    for(const LearnedLayout *layout=learned_layouts;layout->size;layout++) {
        uint32_t offset=(cpu->pc-layout->virt)&0x01FFFFFFu;
        if(offset>=layout->size)continue;
        uint32_t candidate=layout->base+offset;
        if(candidate==*key)continue;
        void(*fn)(SH4CPU*)=phantom_learned_function(cpu,candidate);
        if(fn){*key=candidate;return fn;}
    }
    return phantom_learned_relocated(cpu,key);
}
'''
    return text


def write_table(stage, entries, registry=None, layouts=()):
    if registry is None:
        merged = {}
        active = {entry["guard"] for entry in entries if isinstance(entry, dict)}
        for path in sorted((Path(stage)/"src/game").glob("guards-*.json")):
            match = re.fullmatch(r"guards-([0-9a-f]{12})\.json", path.name)
            if not match or not any(key.startswith("L"+match[1]+":") for key in active):
                # Orphaned stages are deliberately ignored, including their
                # possibly corrupt metadata. No stale owner is executable.
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("format") != REGISTRY:
                raise ValueError("Unknown guard registry format")
            for key, value in data["guards"].items():
                if key in merged and merged[key] != value:
                    raise ValueError("Conflicting complete parent guard")
                merged[key] = value
        registry = dict(guards=merged)
    text, stats = table_source(entries, registry, layouts)
    target = Path(stage)/"src/game/learned_table.c"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    (target.parent/"guard-table-stats.json").write_text(json.dumps(stats,indent=2),encoding="utf-8")
    return stats


def original_table_source(registry):
    text,stats=table_source(registry["entries"],registry)
    text=text.replace("phantom_learned_function","phantom_original_selected_unused")
    text=text.replace("phantom_identity_compared_bytes","phantom_original_compared_bytes")
    text=text.replace("phantom_learned_rejection_identity","phantom_original_rejection_identity_unused")
    text=text.replace("phantom_learned_virtual","phantom_original_virtual_unused")
    # This shared generator also emits selectors unused by the BOOT matcher.
    # Keep them private without breaking strict warning builds of this table.
    text=text.replace("void (*phantom_original_selected_unused", "static __attribute__((unused)) void (*phantom_original_selected_unused")
    text=text.replace("void (*phantom_original_virtual_unused", "static __attribute__((unused)) void (*phantom_original_virtual_unused")
    text=text.replace("int phantom_original_rejection_identity_unused", "static __attribute__((unused)) int phantom_original_rejection_identity_unused")
    text+=r'''
/* translated is the exact key that supplied fn; live is its current P1 key.
 * MMU execution uses cpu->pc as the virtual root and translates each segment.
 * Nontranslated dispatcher stubs retain their existing non-code behavior. */
int phantom_original_matches(SH4CPU *cpu,uint32_t translated,uint32_t live) {
    uint32_t lo=0,hi=ENTRY_COUNT;
    while(lo<hi){uint32_t mid=lo+(hi-lo)/2;if(guard_entries[mid].address<translated)lo=mid+1;else hi=mid;}
    if(lo==ENTRY_COUNT||guard_entries[lo].address!=translated)return 1;
    if(!cpu||!cpu->ram)return 0;
    GuardMemory memory;guard_memory_init(&memory,cpu,translated,live);
    return complete_guard(cpu,guard_entries[lo].component,&memory);
}
/* Same physical lookup rule as the dispatcher, with no CPU/global mutation. */
int phantom_original_rejection_identity(SH4CPU *cpu,uint32_t live,uint64_t *identity) {
    if(live<0x8c000000u||live>=0x8d000000u)return 0;
    uint32_t lo=0,hi=ENTRY_COUNT;
    while(lo<hi){uint32_t mid=lo+(hi-lo)/2;if(guard_entries[mid].address<live)lo=mid+1;else hi=mid;}
    if(lo<ENTRY_COUNT&&guard_entries[lo].address==live)return rejection_identity_at(cpu,live,live,identity);
    if(live>=0x8c004000u&&live<0x8c008000u)return rejection_identity_at(cpu,live+0xc100u,live,identity);
    return 0;
}
'''
    return text,stats
