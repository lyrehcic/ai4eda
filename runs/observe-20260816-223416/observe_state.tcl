set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/agent/runs/observe-20260816-223416
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
puts "AGENT_STAGE|LIBRARIES"
read_db /workspace/agent/runs/episodes/l1-exact-audit-04/states/state_002.odb
puts "AGENT_STAGE|DB"
read_sdc /workspace/orfs/flow/results/asap7/jpeg/base/6_final.sdc
puts "AGENT_STAGE|SDC"
read_spef /workspace/orfs/flow/results/asap7/jpeg/base/6_final.spef
puts "AGENT_STAGE|SPEF"
source /OpenROAD-flow-scripts/flow/platforms/asap7/setRC.tcl
puts "AGENT_STAGE|RC"
puts "AGENT_STAGE|SEED_STATE"
puts "AGENT_OBSERVATION_BEGIN"
puts "AGENT_STAGE|OBSERVATION"
report_wns
report_tns
puts "AGENT_STAGE|PATHS_BEGIN"
puts "AGENT_PATHS_JSON_BEGIN"
report_checks -path_delay max -path_group reg2reg -endpoint_path_count 5 -format json -fields {capacitance slew fanout net input_pin}
puts "AGENT_PATHS_JSON_END"
puts "AGENT_STAGE|PATHS_END"
puts "AGENT_OBSERVATION_END"
exit
