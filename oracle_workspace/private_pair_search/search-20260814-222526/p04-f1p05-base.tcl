set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/oracle
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
puts "ORACLE|STAGE|LIBRARIES_READY"
read_db /workspace/orfs/flow/results/asap7/jpeg/base/6_final.odb
puts "ORACLE|STAGE|DB_LOADED"
read_sdc /workspace/orfs/flow/results/asap7/jpeg/base/6_final.sdc
puts "ORACLE|STAGE|SDC_LOADED"
source /OpenROAD-flow-scripts/flow/platforms/asap7/setRC.tcl
read_spef /workspace/orfs/flow/results/asap7/jpeg/base/6_final.spef
puts "ORACLE|STAGE|SPEF_LOADED"
set_timing_derate -late -cell_delay 1.05 [get_cells {u29730 u29731}]
puts "ORACLE|STAGE|DERATE_APPLIED"
puts "ORACLE|PLACEMENT|1"
puts "ORACLE|BASE_WNS"
report_wns
puts "ORACLE|BASE_TNS"
report_tns

exit
