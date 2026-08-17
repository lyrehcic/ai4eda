set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/oracle
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
read_db /mnt/d/OpenROAD/OpenROAD-flow-scripts/flow/results/asap7/jpeg/base/6_final.odb
read_sdc /mnt/d/OpenROAD/OpenROAD-flow-scripts/flow/results/asap7/jpeg/base/6_final.sdc
source /OpenROAD-flow-scripts/flow/platforms/asap7/setRC.tcl
read_spef /mnt/d/OpenROAD/OpenROAD-flow-scripts/flow/results/asap7/jpeg/base/6_final.spef
set_timing_derate -late -cell_delay 1.15 [get_cells {u29722 u29729}]
puts "ORACLE|PLACEMENT|1"
puts "ORACLE|BASE_WNS"
report_wns
puts "ORACLE|BASE_TNS"
report_tns

exit
