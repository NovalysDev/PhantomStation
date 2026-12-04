
uint32_t sh4_rte_count,sh4_rte_pc,sh4_rte_sp;
void (*sh4_on_exception)(SH4CPU *cpu);
static int irq=3,deep;
static uintptr_t original_marker,restoring_marker;
int sh4_irq_depth(void){return irq;}
void sh4_set_irq_depth(int value){irq=value;}
static uint32_t vectors;
uint32_t sh4_irq_vectors(void){return vectors;}
void sh4_set_irq_vectors(uint32_t mask){vectors=mask;}
int sh4_api_return_pending(void){return 0;}
void (*sh4_native_unwind_hook)(uintptr_t frame);
int sh4_wince_threads(void){return 0;}
void dcrecomp_dump_calltrace(int n){(void)n;}
static void done(const char *route,unsigned long long canary){
    printf("{\"route\":\"%s\",\"canary\":%llu,\"fibers\":%d,\"saved_mark\":%llu,\"original_marker\":%llu,\"restoring_marker\":%llu}\n",
      route,canary,g_count,(unsigned long long)g_resume[0].mark,
      (unsigned long long)original_marker,(unsigned long long)restoring_marker);
    fflush(stdout);exit(0);
}
void func_8C001000(SH4CPU *cpu);
void func_8C002000(SH4CPU *cpu);
__attribute__((noinline)) static void restore_from_new_stack(SH4CPU *cpu){
    cpu->r[15]=0x8c030000;cpu->pr=0x8c001234;cpu->pc=0x8c009000;
    phantom_stack_switched(cpu,0x8c040000,0x8c004321,1);
    done("restore_returned",0);
}

/* BEGIN_TRANSLATED_BODY */

void func_8C001000(SH4CPU *cpu) {
    volatile unsigned long long canary=0x1122334455667788ULL;
    original_marker=(uintptr_t)&canary;
    cpu->r[4]=0x8c050000;cpu->r[15]=0x8c030000;cpu->pr=0x8c001234;
    if (phantom_ctx_save(phantom_setjmp_slot(cpu))) {
        done("native_resume",canary);
    }
    func_8C002000(cpu); /* fall-through */
}
void func_8C002000(SH4CPU *cpu) {
    volatile unsigned char scratch[4096];
    for(unsigned i=0;i<sizeof scratch;i++)scratch[i]=0x5a;
    restoring_marker=(uintptr_t)&scratch[0];
    restore_from_new_stack(cpu);
}

/* END_TRANSLATED_BODY */

void sh4_call_indirect(SH4CPU *cpu){
    (void)cpu;done("restarted_fiber",0x1122334455667788ULL);
}
int main(void){
    SH4CPU cpu={0};
    if(!fibers_ready(&cpu))return 1;
    phantom_threads_enable();
    func_8C001000(&cpu);return 2;
}
