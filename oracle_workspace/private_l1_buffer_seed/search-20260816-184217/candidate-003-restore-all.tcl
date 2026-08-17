set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/agent/oracle_workspace/private_l1_buffer_seed
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
read_db /workspace/agent/oracle_workspace/private_l1_buffer_seed/search-20260816-184217/candidate-003.odb
read_sdc /workspace/orfs/flow/results/asap7/jpeg/base/6_final.sdc
source /OpenROAD-flow-scripts/flow/platforms/asap7/setRC.tcl
remove_fillers
estimate_parasitics -placement
puts "ORACLE|BASE"
report_wns
set remove_target [get_cells -hierarchical -quiet {*oracle_l1_buf_1* *oracle_l1_buf_2*}]
if {$remove_target eq ""} {
  puts "ORACLE|REMOVE_TARGET|0"
  exit 3
}
puts "ORACLE|REMOVE_TARGET|1"
rsz::remove_buffers_cmd $remove_target
puts "ORACLE|REMOVE_DONE"
detailed_placement -max_displacement 5
if {[catch {check_placement} placement_error]} { puts "ORACLE|PLACEMENT|0"; exit 2 }
puts "ORACLE|RESTORE"
estimate_parasitics -placement
report_wns
puts "ORACLE|PLACEMENT|1"
exit
