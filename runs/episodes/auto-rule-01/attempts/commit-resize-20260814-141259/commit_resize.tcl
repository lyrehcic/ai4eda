set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/agent/runs/episodes/auto-rule-01/attempts/commit-resize-20260814-141259
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
read_db /workspace/agent/runs/episodes/auto-rule-01/states/state_000.odb
read_sdc /workspace/orfs/flow/results/asap7/jpeg/base/6_final.sdc
read_spef /workspace/orfs/flow/results/asap7/jpeg/base/6_final.spef
source /OpenROAD-flow-scripts/flow/platforms/asap7/setRC.tcl
source /workspace/agent/cases/jpeg-local-derate-01/hidden/perturbation.tcl
puts "========== COMMIT_BASELINE =========="
report_wns
report_tns
puts "========== COMMIT_ACTION =========="
puts "replace_cell u29738 MAJx3_ASAP7_75t_R"
replace_cell u29738 MAJx3_ASAP7_75t_R
remove_fillers
detailed_placement -max_displacement 5
if {[catch {check_placement} placement_error]} {
  puts "AGENT_PLACEMENT_CHECK=error|$placement_error"
  exit 2
} else {
  puts "AGENT_PLACEMENT_CHECK=ok"
}
puts "========== COMMIT_CANDIDATE =========="
report_wns
report_tns
write_db /workspace/agent/runs/episodes/auto-rule-01/states/.candidate_state_001.odb
exit
