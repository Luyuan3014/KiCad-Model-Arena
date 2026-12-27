"""Tool allowlists and per-board environment shared by the arena and the KiCad probe."""

LEGACY_TOOLS="""kicad_get_version kicad_get_project_info project_get_next_action lib_get_symbol_info lib_get_footprint_info
lib_search_symbols lib_search_footprints sch_add_symbol sch_add_component sch_add_wire sch_add_power_symbol
sch_add_no_connect sch_add_label sch_add_labels sch_add_missing_junctions sch_apply_plan sch_preview_plan
sch_build_circuit sch_verify_plan sch_get_symbols sch_get_wires sch_get_pin_positions sch_get_bounding_boxes
sch_get_connectivity_graph sch_get_circuit_ir sch_get_net_names sch_get_labels sch_trace_net sch_get_sheet_info
sch_delete_wire sch_delete_symbol sch_delete_no_connect sch_delete_label sch_move_symbol sch_move_label
sch_modify_property sch_update_properties sch_modify_label sch_route_wire_between_pins sch_render_png
sch_visual_qa sch_autoplace_fields sch_fix_readability sch_set_title_block_info sch_check_power_flags
sch_analyze_net_compilation schematic_connectivity_gate lib_assign_footprint run_erc run_drc export_sch_pdf
export_netlist export_pcb_pdf pcb_sync_from_schematic pcb_get_board_summary pcb_get_footprints pcb_get_nets
pcb_get_tracks pcb_get_ratsnest pcb_get_design_rules pcb_auto_place_by_schematic pcb_auto_place_force_directed
pcb_place_decoupling_caps pcb_align_footprints pcb_visual_qa pcb_get_live_edit_state get_unconnected_nets
route_plan_between_pads route_apply_candidate route_plan_one_through_via route_apply_one_through_via_candidate
pcb_transfer_quality_gate validate_footprints_vs_schematic pcb_save pcb_move_footprint pcb_add_track pcb_add_track_segment pcb_route_trace pcb_add_tracks_bulk pcb_add_text pcb_add_via pcb_add_zone pcb_refill_zones pcb_get_zones pcb_get_vias""".split()
MODE_IDS=('legacy','standard','full','engineer')
DEFAULT_MODE='standard'
MODES={
    'legacy':{'label':'传统模式','desc':'旧工具白名单（不含 PCB 删除、事务回滚与原理图回滚）'},
    'standard':{'label':'标准模式','desc':'新增 PCB 删除、事务提交/回滚/回退、编辑组与原理图计划回滚'},
    'full':{'label':'增强模式','desc':'在标准模式上增加 KiCad 仿真、布线与 SI/PDN/EMC/热分析工具'},
    'engineer':{'label':'自主模式','desc':'标准能力加仿真、布线与分析工具；仅用于 open-led 自主题'},
}
STANDARD_EXTRA="""pcb_delete_items pcb_delete_object pcb_begin_commit pcb_push_commit pcb_drop_commit pcb_revert
pcb_apply_edit_group sch_rollback_plan sch_plan_from_spec""".split()
ENHANCED_EXTRA="""export_spice_netlist sim_add_spice_directive sim_assign_spice_model sim_check_stability
sim_list_spice_libraries sim_remove_spice_library sim_validate_spice_setup sim_run_ac_analysis sim_run_dc_sweep
sim_run_operating_point sim_run_transient route_plan_straight_differential_pair
route_apply_straight_differential_pair_candidate route_plan_coupled_differential_pair
route_apply_coupled_differential_pair_candidate route_from_pad_to_pad route_differential_pair
route_autoroute_freerouting route_export_dsn route_apply_ses pcb_get_pads pcb_get_shapes pcb_get_layers
pcb_get_net_statistics get_courtyard_violations get_silk_to_pad_violations pcb_check_creepage_clearance
validate_design schematic_design_rule_check schematic_quality_gate pcb_quality_gate pcb_placement_quality_gate
check_power_integrity pdn_calculate_voltage_drop pdn_check_copper_weight pdn_recommend_decoupling_caps
thermal_calculate_via_count thermal_check_copper_pour thermal_simulate_plane_spreading
si_calculate_decoupling_placement si_calculate_trace_impedance si_calculate_trace_width_for_impedance
si_analyze_high_speed_channel si_check_differential_pair_skew si_check_via_stub si_get_solver_capabilities
lib_get_datasheet_url si_list_dielectric_materials si_validate_length_matching emc_check_decoupling_placement
emc_check_differential_pair_symmetry emc_check_ground_plane_voids emc_check_high_speed_routing_rules
emc_check_return_path_continuity emc_check_split_plane_crossing emc_check_via_stitching""".split()
MODE_TOOLS={
    'legacy':list(LEGACY_TOOLS),
    'standard':list(dict.fromkeys(LEGACY_TOOLS+STANDARD_EXTRA)),
    'full':list(dict.fromkeys(LEGACY_TOOLS+STANDARD_EXTRA+ENHANCED_EXTRA)),
    'engineer':list(dict.fromkeys(LEGACY_TOOLS+STANDARD_EXTRA+ENHANCED_EXTRA)),
}


def mcp_environment(folder, mode):
    sock='ipc://'+str(folder/'api.sock')
    return {'KICAD_MCP_PROJECT_DIR':str(folder),'KICAD_MCP_WORKSPACE_ROOT':str(folder),
         'KICAD_MCP_OUTPUT_DIR':str(folder/'output'),'KICAD_API_SOCKET':sock,'KICAD_MCP_KICAD_SOCKET_PATH':sock,
         'KICAD_MCP_PROFILE':'full','KICAD_MCP_OPERATING_MODE':'write' if mode in ('legacy','standard') else 'experimental',
         'KICAD_MCP_FILTER_RUNTIME_TOOLS':'true'}
