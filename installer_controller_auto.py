"""Sélectionne une manette détectée pour le joueur 1 dans le lanceur PS1."""
from pathlib import Path


def install_controller_auto(project):
    root = Path(project)
    ui = root / 'recomp-ui/src/common/backends/imgui/launcher_imgui.cpp'
    source = ui.read_text(encoding='utf-8')
    template = Path(__file__).with_name('phantom_controller_auto.hpp')
    target = ui.parent / 'phantom_controller_auto.hpp'
    if 'PHANTOM_CONTROLLER_AUTO_V1' not in source:
        declarations = 'void draw_source_selectables(LauncherModel* m, int p) {'
        first = '    bool first_present_marked = false;'
        sync = '            launcher_binds_sync_psx_pad_sources(m, g_pads, g_pad_count);'
        if any(source.count(anchor) != 1 for anchor in (declarations, first, sync)):
            raise ValueError('Sélection automatique de manette impossible dans ce lanceur.')
        source = source.replace(declarations, '#include "phantom_controller_auto.hpp"\n\n' + declarations, 1)
        source = source.replace(first, first + '\n    bool phantom_controller_auto_done = false; // PHANTOM_CONTROLLER_AUTO_V1', 1)
        source = source.replace(sync, sync + '\n            if (!phantom_controller_auto_done)\n'
            '                phantom_controller_auto_done = phantom_select_first_controller(m, g_pads, g_pad_count);', 1)
    target.write_text(template.read_text(encoding='utf-8'), encoding='utf-8', newline='\n')
    ui.write_text(source, encoding='utf-8', newline='\n')
    # The project is cloned from a pinned dependency, not from the owner's
    # working runtime. Install the native route into every newly built project.
    runtime = root / 'psxrecomp/runtime/src'
    main = runtime / 'main.cpp'
    native = main.read_text(encoding='utf-8')
    marker = '// PHANTOM_SELECTED_CONTROLLERS_V1'
    if marker not in native:
        before_open = 'static int device_claimed_by_other('
        refresh = '    psx_local_mouse_reset();\n    const int netplay = psx_netplay_active();'
        open_player = '        if (p.kind == 2) open_player(p, s);'
        if any(native.count(anchor) != 1 for anchor in (before_open, refresh, open_player)):
            raise ValueError('Attribution physique des manettes impossible dans ce runtime PS1.')
        native = native.replace(before_open, marker + '\n#include "phantom_ps1_controllers.hpp"\n\n' + before_open, 1)
        native = native.replace(refresh, refresh + '\n    const bool phantom_selected_inputs = phantom_refresh_selected_controllers();', 1)
        native = native.replace(open_player, '        if (!phantom_selected_inputs && p.kind == 2) open_player(p, s);', 1)
    for name in ('phantom_controller_selection.h', 'phantom_ps1_controllers.hpp'):
        (runtime / name).write_text(Path(__file__).with_name(name).read_text(encoding='utf-8'), encoding='utf-8', newline='\n')
    main.write_text(native, encoding='utf-8', newline='\n')
