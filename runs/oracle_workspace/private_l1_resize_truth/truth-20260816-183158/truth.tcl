set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/agent/runs/oracle_workspace/private_l1_resize_truth
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
read_db /workspace/orfs/flow/results/asap7/jpeg/base/6_final.odb
read_sdc /workspace/orfs/flow/results/asap7/jpeg/base/6_final.sdc
read_spef /workspace/orfs/flow/results/asap7/jpeg/base/6_final.spef
source /OpenROAD-flow-scripts/flow/platforms/asap7/setRC.tcl
set target [get_cells u29725]
set before_master [get_property $target master]
puts "ORACLE|MASTER_BEFORE_REFERENCE|[expr {$before_master eq "AND2x4_ASAP7_75t_R"}]"
puts "ORACLE|BASE_WNS"
report_wns -digits 6
puts "ORACLE|BASE_THROUGH_JSON_BEGIN"
report_checks -through [get_pins {u29725/*}] -path_delay max -format json -digits 6
puts "ORACLE|BASE_THROUGH_JSON_END"
remove_fillers
if {[catch {replace_cell u29725 AND2x1_ASAP7_75t_R} replace_error]} { puts "ORACLE|REPLACE_OK|0"; exit 2 }
puts "ORACLE|REPLACE_OK|1"
set after_master [get_property [get_cells u29725] master]
puts "ORACLE|MASTER_AFTER_WEAK|[expr {$after_master eq "AND2x1_ASAP7_75t_R"}]"
detailed_placement -max_displacement 5
if {[catch {check_placement} placement_error]} { puts "ORACLE|PLACEMENT_OK|0"; exit 2 }
puts "ORACLE|PLACEMENT_OK|1"
puts "ORACLE|WEAK_WNS"
report_wns -digits 6
puts "ORACLE|WEAK_THROUGH_JSON_BEGIN"
report_checks -through [get_pins {u29725/*}] -path_delay max -format json -digits 6
puts "ORACLE|WEAK_THROUGH_JSON_END"
if {[catch {replace_cell u29725 AND2x4_ASAP7_75t_R} restore_error]} { puts "ORACLE|RESTORE_OK|0"; exit 3 }
puts "ORACLE|RESTORE_OK|1"
set restored_master [get_property [get_cells u29725] master]
puts "ORACLE|MASTER_AFTER_RESTORE|[expr {$restored_master eq "AND2x4_ASAP7_75t_R"}]"
detailed_placement -max_displacement 5
if {[catch {check_placement} restore_placement_error]} { puts "ORACLE|RESTORE_PLACEMENT_OK|0"; exit 3 }
puts "ORACLE|RESTORE_PLACEMENT_OK|1"
puts "ORACLE|RESTORED_WNS"
report_wns -digits 6
puts "ORACLE|RESTORED_THROUGH_JSON_BEGIN"
report_checks -through [get_pins {u29725/*}] -path_delay max -format json -digits 6
puts "ORACLE|RESTORED_THROUGH_JSON_END"
exit
