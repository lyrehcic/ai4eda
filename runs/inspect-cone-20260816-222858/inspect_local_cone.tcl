set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/agent/runs/inspect-cone-20260816-222858
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
read_db /workspace/agent/runs/episodes/l1-exact-audit-04/states/state_000.odb
read_sdc /workspace/orfs/flow/results/asap7/jpeg/base/6_final.sdc
read_spef /workspace/orfs/flow/results/asap7/jpeg/base/6_final.spef
source /OpenROAD-flow-scripts/flow/platforms/asap7/setRC.tcl
set target [get_cells u29720]
if {[llength $target] != 1} { puts "AGENT_ERROR|target instance not found or ambiguous"; exit 2 }
set target_lib_cell [get_lib_cells -of_objects $target]
puts "AGENT_META|instance|[get_full_name $target]"
puts "AGENT_META|master_full|[get_full_name $target_lib_cell]"
puts "AGENT_PINS_BEGIN"
set local_nets {}
foreach pin [get_pins u29720/*] {
  set pin_nets [get_nets -of_objects $pin]
  if {[llength $pin_nets] == 0} { puts "AGENT_PIN|[get_full_name $pin]|[get_property $pin direction]|" }
  foreach pin_net $pin_nets {
    set net_name [get_full_name $pin_net]
    lappend local_nets $net_name
    puts "AGENT_PIN|[get_full_name $pin]|[get_property $pin direction]|$net_name"
  }
}
puts "AGENT_PINS_END"
puts "AGENT_PATHS_JSON_BEGIN"
report_checks -through [get_pins u29720/*] -path_delay max -path_group reg2reg -endpoint_path_count 4 -format json -fields {capacitance slew fanout net input_pin}
puts "AGENT_PATHS_JSON_END"
puts "AGENT_NET_REPORTS_BEGIN"
foreach net_name [lsort -unique $local_nets] { puts "AGENT_NET_BEGIN|$net_name"; report_net -digits 3 $net_name; puts "AGENT_NET_END|$net_name" }
puts "AGENT_NET_REPORTS_END"
exit
