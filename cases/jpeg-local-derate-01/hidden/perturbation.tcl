# Hidden environment perturbation: agent will not receive this file.
set hotspot_cells [get_cells {u29729 u29732 u29736 u29739}]
set_timing_derate -late -cell_delay 1.25 $hotspot_cells
puts "Applied hidden late cell-delay derate to 4 local hotspot instances."
