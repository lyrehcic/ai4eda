set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/agent/oracle_workspace/private_l1_buffer_seed
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
read_db /workspace/orfs/flow/results/asap7/jpeg/base/6_final.odb
read_sdc /workspace/orfs/flow/results/asap7/jpeg/base/6_final.sdc
source /OpenROAD-flow-scripts/flow/platforms/asap7/setRC.tcl
remove_fillers
estimate_parasitics -placement
puts "ORACLE|BASE"
report_wns
insert_buffer -buffer_cell BUFx2_ASAP7_75t_R -load_pins [get_pins {u29721/B}] -location {0.647 1.917} -buffer_name oracle_l1_buf_1 -net_name oracle_l1_net_1
detailed_placement -max_displacement 5
if {[catch {check_placement} placement_error]} { puts "ORACLE|PLACEMENT|0"; exit 2 }
insert_buffer -buffer_cell BUFx2_ASAP7_75t_R -load_pins [get_pins {u30857/A1}] -location {0.575 1.985} -buffer_name oracle_l1_buf_2 -net_name oracle_l1_net_2
detailed_placement -max_displacement 5
if {[catch {check_placement} placement_error]} { puts "ORACLE|PLACEMENT|0"; exit 2 }
set inserted_target [get_cells -hierarchical -quiet *oracle_l1_buf_*]
if {$inserted_target eq ""} {
  puts "ORACLE|INSERTED_TARGET|0"
  exit 3
}
puts "ORACLE|INSERTED_TARGET|1"
puts "ORACLE|FINAL"
estimate_parasitics -placement
report_wns
puts "ORACLE|PATHS_BEGIN"
report_checks -path_delay max -path_group reg2reg -endpoint_path_count 5 -format json -fields {capacitance slew fanout net input_pin}
puts "ORACLE|PATHS_END"
puts "ORACLE|PLACEMENT|1"
write_db /workspace/agent/oracle_workspace/private_l1_buffer_seed/search-20260816-184217/candidate-008.odb
exit
