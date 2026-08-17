set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/agent/oracle_workspace/private_native_repair_semantics/reports
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
read_db /workspace/orfs/flow/results/asap7/jpeg/base/6_final.odb
read_sdc /workspace/orfs/flow/results/asap7/jpeg/base/6_final.sdc
source /OpenROAD-flow-scripts/flow/platforms/asap7/setRC.tcl
remove_fillers
estimate_parasitics -placement
set seed_cells [get_cells {u29720 u29722}]
set_timing_derate -late -cell_delay 1.25 $seed_cells
puts "NATIVE|SETUP_READY"
puts "NATIVE|BASE_BUFFER_COUNT [sizeof_collection [get_cells rebuffer*]]"
puts "NATIVE|BASE_WNS"
report_wns
puts "NATIVE|BASE_TNS"
report_tns

# Native insertion only: an isolated semantic probe, never a benchmark action.
puts "NATIVE|BUFFER_BEGIN"
repair_timing -setup -sequence buffer
puts "NATIVE|BUFFER_DONE"
detailed_placement -max_displacement 5
check_placement
estimate_parasitics -placement
puts "NATIVE|INSERTED_BUFFER_COUNT [sizeof_collection [get_cells rebuffer*]]"
puts "NATIVE|INSERTED_WNS"
report_wns
puts "NATIVE|INSERTED_TNS"
report_tns

# Restore the injected derate so native unbuffer can assess whether the added
# buffer is removable under the clean timing objective.
set_timing_derate -late -cell_delay 1.0 $seed_cells
estimate_parasitics -placement
puts "NATIVE|UNBUFFER_BEGIN"
repair_timing -setup -sequence unbuffer
puts "NATIVE|UNBUFFER_DONE"
detailed_placement -max_displacement 5
check_placement
estimate_parasitics -placement
puts "NATIVE|REMOVED_BUFFER_COUNT [sizeof_collection [get_cells rebuffer*]]"
puts "NATIVE|REMOVED_WNS"
report_wns
puts "NATIVE|REMOVED_TNS"
report_tns
puts "NATIVE|FLOATING_BEGIN"
report_floating_nets
puts "NATIVE|FLOATING_END"
puts "NATIVE|OVERDRIVEN_BEGIN"
report_overdriven_nets
puts "NATIVE|OVERDRIVEN_END"
exit
