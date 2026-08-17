set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/oracle
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
read_db /workspace/orfs/flow/results/asap7/jpeg/base/6_final.odb
read_sdc /workspace/orfs/flow/results/asap7/jpeg/base/6_final.sdc
source /OpenROAD-flow-scripts/flow/platforms/asap7/setRC.tcl
puts "ORACLE|SETUP_READY"
puts "ORACLE|FILLERS_REMOVE_BEGIN"
remove_fillers
puts "ORACLE|FILLERS_REMOVED"
estimate_parasitics -placement
set_timing_derate -late -cell_delay 1.25 [get_cells {u29720 u30872}]
puts "ORACLE|DERATE_APPLIED"
puts "ORACLE|BASE_WNS"
report_wns
puts "ORACLE|BASE_TNS"
report_tns
puts "ORACLE|BASE_TIMING_DONE"
puts "ORACLE|INSERT_BEGIN"
insert_buffer -buffer_cell BUFx2_ASAP7_75t_R -load_pins [get_pins {u30872/B}] -location {0.658 1.89} -buffer_name oracle_buf_1 -net_name oracle_buf_net_1
puts "ORACLE|INSERT_DONE"
puts "ORACLE|PLACEMENT_BEGIN"
detailed_placement -max_displacement 5
if {[catch {check_placement} placement_err]} { puts "ORACLE|PLACEMENT|0"; puts $placement_err; exit 2 }
puts "ORACLE|PLACEMENT|1"
estimate_parasitics -placement
puts "ORACLE|CANDIDATE_WNS"
report_wns
puts "ORACLE|CANDIDATE_TNS"
report_tns
puts "ORACLE|RESTORE_BEGIN"
set remove_target [get_cells -hierarchical -quiet *oracle_buf_1*]
if {$remove_target eq ""} {
  puts "ORACLE|REMOVE_TARGET|0"
  puts "No uniquely named inserted buffer object was found."
  exit 3
}
puts "ORACLE|REMOVE_TARGET|1"
rsz::remove_buffers_cmd $remove_target
puts "ORACLE|REMOVE_DONE"
detailed_placement -max_displacement 5
if {[catch {check_placement} restore_err]} { puts "ORACLE|RESTORE_PLACEMENT|0"; puts $restore_err; exit 2 }
puts "ORACLE|RESTORE_PLACEMENT|1"
estimate_parasitics -placement
puts "ORACLE|RESTORED_WNS"
report_wns
puts "ORACLE|RESTORED_TNS"
report_tns
exit
