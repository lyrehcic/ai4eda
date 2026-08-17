set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/agent/runs/measure-ppa-20260816-223555
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
read_db /workspace/agent/runs/episodes/l1-exact-audit-04/states/state_002.odb
read_sdc /workspace/orfs/flow/results/asap7/jpeg/base/6_final.sdc
read_spef /workspace/orfs/flow/results/asap7/jpeg/base/6_final.spef
source /OpenROAD-flow-scripts/flow/platforms/asap7/setRC.tcl
puts "AGENT_PPA|wns|[report_wns]"
puts "AGENT_PPA|tns|[report_tns]"
puts "AGENT_EXACT_SETUP_JSON_BEGIN"
report_checks -path_delay max -path_group reg2reg -endpoint_path_count 1 -format json -digits 6
puts "AGENT_EXACT_SETUP_JSON_END"
puts "AGENT_PPA|AREA_BEGIN"
report_design_area
puts "AGENT_PPA|AREA_END"
if {[catch {report_power} power_error]} {
  puts "AGENT_PPA|power_status|unavailable"
  puts "AGENT_PPA|power_error|$power_error"
} else {
  puts "AGENT_PPA|power_status|reported"
}
exit
