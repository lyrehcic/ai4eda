set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/cases/jpeg-local-derate-01/visible
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
read_db /workspace/orfs/flow/results/asap7/jpeg/base/6_final.odb
read_sdc /workspace/orfs/flow/results/asap7/jpeg/base/6_final.sdc
read_spef /workspace/orfs/flow/results/asap7/jpeg/base/6_final.spef
source /OpenROAD-flow-scripts/flow/platforms/asap7/setRC.tcl
source /workspace/cases/jpeg-local-derate-01/hidden/perturbation.tcl
puts "========== JPEG ASAP7 local late-delay case: 680 ps =========="
puts "========== WNS =========="
report_wns
puts "========== TNS =========="
report_tns
puts "========== top failing paths =========="
report_checks -path_delay max -group_path_count 5 -endpoint_path_count 3 -fields {slew cap input net fanout} -format full_clock_expanded
exit
