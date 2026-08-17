set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/agent/runs/candidate-catalog-20260816-223503
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
read_db /workspace/agent/runs/episodes/l1-exact-audit-04/states/state_002.odb
set target [get_cells u29720]
if {[llength $target] != 1} {
  puts "AGENT_ERROR|target instance not found or ambiguous: u29720"
  exit 2
}
set target_lib_cell [get_lib_cells -of_objects $target]
puts "AGENT_META|instance|[get_full_name $target]"
puts "AGENT_META|master_full|[get_full_name $target_lib_cell]"
puts "AGENT_EQUIV_BEGIN"
report_equiv_cells -all $target_lib_cell
puts "AGENT_EQUIV_END"
puts "AGENT_FILTERED_BUFFERS_BEGIN"
report_buffers -filtered
puts "AGENT_FILTERED_BUFFERS_END"
exit
