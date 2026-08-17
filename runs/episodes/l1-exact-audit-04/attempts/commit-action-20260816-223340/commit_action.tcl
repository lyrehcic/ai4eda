set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/agent/runs/episodes/l1-exact-audit-04/attempts/commit-action-20260816-223340
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
read_db /workspace/agent/runs/episodes/l1-exact-audit-04/states/state_001.odb
read_sdc /workspace/orfs/flow/results/asap7/jpeg/base/6_final.sdc
read_spef /workspace/orfs/flow/results/asap7/jpeg/base/6_final.spef
source /OpenROAD-flow-scripts/flow/platforms/asap7/setRC.tcl
remove_fillers
puts "========== PLACEMENT_ESTIMATE_BASELINE =========="
estimate_parasitics -placement
report_wns
report_tns
	puts "========== COMMIT_ACTION =========="
	puts "AGENT_ACTION_TYPE=remove_buffer"
	set eco_remove_target [get_cells -hierarchical -quiet {oracle_l1_buf_220959}]
if {[llength $eco_remove_target] != 1} {
  puts "AGENT_REMOVE_TARGET=error|resolved=[llength $eco_remove_target]"
  exit 2
}
puts "AGENT_REMOVE_TARGET=ok|resolved=1"
rsz::remove_buffers_cmd $eco_remove_target
	detailed_placement -max_displacement 5
if {[catch {check_placement} placement_error]} { puts "AGENT_PLACEMENT_CHECK=error|$placement_error"; exit 2 } else { puts "AGENT_PLACEMENT_CHECK=ok" }
puts "========== PLACEMENT_ESTIMATE_CANDIDATE =========="
estimate_parasitics -placement
report_wns
report_tns
write_db /workspace/agent/runs/episodes/l1-exact-audit-04/states/.candidate_state_002.odb
exit
