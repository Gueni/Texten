#?----------------------------------------------------------------------------------------------------------------------------------------------------------------------
#?   ___  ____   ____     __  __    _  _____ ____  _____  __     ____    _    ____
#?  / _ \| __ ) / ___|   |  \/  |  / \|_   _|  _ \|_ _\ \/ /    |  _ \  / \  | __ )
#? | | | |  _ \| |       | |\/| | / _ \ | | | |_) || | \  /_____| | | |/ _ \ |  _ \
#? | |_| | |_) | |___    | |  | |/ ___ \| | |  _ < | | /  \_____| |_| / ___ \| |_) |
#?  \___/|____/ \____|   |_|  |_/_/   \_\_| |_| \_\___/_/\_\    |____/_/   \_\____/
#?
#?----------------------------------------------------------------------------------------------------------------------------------------------------------------------
#!----------------------------------------------------------------------------------------------------------------------------------------------------------------------
#!   OBC-only copy of Param_Dicts.py for the 3-phase matrix converter + DAB OBC (OBC_MatrixDAB.plecs).
#!   Everything DCDC-specific (PSFB, Rbox, rails, LV filter, buck/boost controllers, ...) is removed.
#!
#!   Two kinds of entries per component:
#!     - plain keys (Grid.Vrms, Filter.Lf, Lr.L, Trafo.Np, ...): exactly what the ideal model reads now (OBC_param.*)
#!     - library dicts (Lf_choke, Cf_bank, Lr_choke, Trafo_lib, Matrix_Sxx, Secondary_Sxx, Co_bank, Load_lib):
#!       same format as Param_Dicts.py / CustomLibraries masks, for the rebuild with library blocks
#!----------------------------------------------------------------------------------------------------------------------------------------------------------------------
#?----------------------------------------------------------------------------------------------------------------------------------------------------------------------
import collections
import copy
import numpy as np
import assets.Components.Battery_Dicts as Battery_Dicts
import assets.Components.Mags_Dicts as Mags_Dicts
import assets.Components.Sensor_Dicts as Sensor_Dicts
import assets.Components.Switches_Dicts as Switches_Dicts
#?----------------------------------------------------------------------------------------------------------------------------------------------------------------------

Mags 		=	copy.deepcopy(Mags_Dicts.AllMagnetics)
Sensors 	=	copy.deepcopy(Sensor_Dicts.AllSensors)
Switches 	=	copy.deepcopy(Switches_Dicts.AllSwitches)
Battery		= 	copy.deepcopy(Battery_Dicts.AllBatteries)

#?----------------------------------------------------------------------------------------------------------------------------------------------------------------------
#! All OBC simulation parameters
#?----------------------------------------------------------------------------------------------------------------------------------------------------------------------

simParams			= 	{																							#*	simulation run parameters
						'tSim'			: 1				,															#?	total simulation time
						'tStart'		: 0.0			,															#?	converter start time
						'Maxstep'		: 1e-7			,															#?	maximum simulation step size
						'Fixedstep'		: 1e-8			,															#?	fixed simulation step size
						'tBegin'		: 0.0			,															#?	start time of probing
						'tSave'			: 0.0			,															#?	start time of data saving
						'tEnd'			: 1				,															#?	end time of probing
						'RelTol'		: 1e-4			,															#?	relative tolerance of solvers
						'ZeroCross'		: 1000			,															#?	max number of consecutive zero-crossings
						'Refine'		: 1																			#?	data refining factor to get more data points
						}

OutputTimes			=	{																							#*	configuration for RPC-based OutputTimes vector
						'tEnd'			: 40e-3			,															#?	last element of Time vector in OutputTimes (2 grid periods)
						'tStart'		: 0.0			,															#?	first element of Time vector in OutputTimes
						'Npoints'		: 4000																		#?	number of sample points of the simulation results through RPC
						}

#! Models Selection
#?----------------------------------------------------------------------------------------------------------------------------------------------------------------------

Probes				= 	{																							#*	probes statuses
						'Electric_Probes'	: 1		,																#?	1->Enable | 2->Disable
						'Control_Probes'	: 1																		#?	1->Enable | 2->Disable
						}

ToFile				=	collections.OrderedDict({																	#*	PLECS built-in data output configuration
						'OutputTimes'		: 2		,																#?	1->Enable | 2->Disable
						'CurrentExport'		: 2		,																#?	1->Enable | 2->Disable
						'VoltageExport'		: 2		,																#?	1->Enable | 2->Disable
						'ThermalExport'		: 2		,																#?	1->Enable | 2->Disable
						'StatsExport'		: 2		,																#?	1->Enable | 2->Disable
						'ControlExport'		: 2		,																#?	1->Enable | 2->Disable
						'FileName'			: ''	,																#?	name of the exported data file
						'FileNameStandalone': ''	,																#?	name of the custom exported data file
						'Tau_deg'			: 1e-9	,																#?	deglitch filter time-constant to remove simulation artifacts
						'Ts'				: 0																		#?	sample time for the data export, 0 for continuous sampling
						})

#! Operating Point & Control
#?----------------------------------------------------------------------------------------------------------------------------------------------------------------------

MCU					= 	{																							#*	microcontroller timings parameters
						'f_pwm'			: 200e6			,															#?	PWM module frequency
						'f_s'			: 100e3			,															#?	switching frequency (matrix + DAB)
						'T_s'			: 10e-6																		#?	switching period
						}

Control				=	{																							#*	modulation / control (model reads fs, phi)
						'fs'			: MCU['f_s']	,															#?	switching frequency of matrix converter and secondary bridge
						'phi'			: 0.1			,															#?	DAB phase shift as fraction of the period (0 ... 0.5), open loop
						'LoopType'		: 0				,															#?	0->open loop (fixed phi) | 1->closed loop (not implemented yet)
						'Targets'		:	{																		#!	targets for a later closed loop
											'Pout'	: 11e3		,													#?	output power target
											'Vout'	: 400		,													#?	output (battery) voltage target
											'Iout'	: 27.5															#?	output current target
											},
						'Tsim'			: simParams['tSim']															#?	simulation time that the reference vectors are calculated with
						}

PWM					= 	{																							#*	PWM / commutation parameters
						'Fs'			: MCU['f_s']	,															#?	switching frequency
						'Ts'			: MCU['T_s']	,															#?	switching period
						'M'				: MCU['f_pwm']/MCU['f_s']	,												#?	gain stage of PWM module MCU.f_pwm/MCU.f_s
						'MatrixCommutation'	: 1		,																#?	1->ideal (both devices of a switch together) | 2->4-step current-based | 3->4-step voltage-based
						'Tstep'			: 50e-9			,															#?	duration of one 4-step commutation step
						'Deadtime_Sec'	: 100e-9		,															#?	secondary full-bridge dead time
						'Edge'			: 0																			#?	sawtooth edge alignment (CustomLibraries Sawthooth Generator)
						}

Initials			=	{																							#*	initial voltages
						'Vout'			: 0.0			,															#?	initial output capacitor voltage
						'Vcf'			: 0.0																		#?	initial filter capacitor voltage
						}

Protection  		=	{																							#*	HW protection thresholds
						'VoMax'			: 470			,															#?	max output voltage before OVLO
						'IoMax'			: 40			,															#?	max output current before OC protection
						'IgMax'			: 40			,															#?	max grid phase current (peak) before OC protection
						'IrMax'			: 80																		#?	max DAB tank (Lr) current before OC protection
						}

#! Grid & Input Filter
#?----------------------------------------------------------------------------------------------------------------------------------------------------------------------

Grid				=	{																							#*	three-phase grid (CustomLibraries EVSE: Vgrid, Fgrid inputs)
						'Config'		: 3				,															#?	1->single-phase | 3->three-phase
						'Vrms'			: 230.0			,															#?	phase rms voltage  -> EVSE Vgrid
						'f'				: 50.0			,															#?	grid frequency     -> EVSE Fgrid
						'Vpk'			: 230.0*np.sqrt(2)	,														#?	phase peak voltage
						'VLLpk'			: 230.0*np.sqrt(6)															#?	line-to-line peak voltage (max blocking voltage of matrix switches)
						}

Filter				=	{																							#*	input LC filter (ideal model)
						'Lf'			: 100e-6		,															#?	filter inductance per phase
						'Rd'			: 5.0			,															#?	damping resistor parallel to Lf
						'Cf'			: 10e-6																		#?	star filter capacitance per phase
						}

Lf_choke			=	copy.deepcopy(Mags['Fastron_1R8'])															#*	filter choke per phase (library: Magnetics/Chokes), loss tables are placeholders from Fastron_1R8
Lf_choke['Config']	=	1																							#	1->constant inductance
Lf_choke['L']		=	Filter['Lf']
Lf_choke['R']		=	0
Lf_choke['C']		=	0
Lf_choke['Rp']		=	Filter['Rd']																				#	damping resistor as parallel resistance

Cf_bank				=	{																							#*	filter capacitor per phase (library: Power/Capacitor Bank)
						'Config'		: 1				,															#?	1->capacitor only | 2->include ESR | 3->include ESR & ESL | 4->variable capacitor | 5->pass | 6->short
						'Csingle'		: Filter['Cf']	,															#?	single capacitor value
						'Rsingle'		: 0				,															#?	ESR of single capacitor
						'Lsingle'		: 0				,															#?	ESL of single capacitor
						'Rleak'			: 'inf'			,															#?	insulation resistance of single capacitor
						'nPar'			: 1				,															#?	number of parallel connections
						'nSer'			: 1				,															#?	number of series connections
						'Vinit'			: Initials['Vcf']	,														#?	capacitor initial voltage
						'Rd'			: 'inf'																		#?	parallel discharge resistor
						}

#! Matrix Converter (3x1, 6 bidirectional switches = 12 MOSFETs, common source)
#?----------------------------------------------------------------------------------------------------------------------------------------------------------------------

Matrix				=	{																							#*	matrix converter (ideal model)
						'Ron'			: 0.0																		#?	on-resistance of the ideal MOSFETs
						}

Matrix_Sga			=	copy.deepcopy(Switches['AIMDQ75R060M1H'])													#*	node g <- phase a (pair Sga/Sag)
Matrix_Sag			=	copy.deepcopy(Switches['AIMDQ75R060M1H'])
Matrix_Sgb			=	copy.deepcopy(Switches['AIMDQ75R060M1H'])													#*	node g <- phase b (pair Sgb/Sbg)
Matrix_Sbg			=	copy.deepcopy(Switches['AIMDQ75R060M1H'])
Matrix_Sgc			=	copy.deepcopy(Switches['AIMDQ75R060M1H'])													#*	node g <- phase c (pair Sgc/Scg)
Matrix_Scg			=	copy.deepcopy(Switches['AIMDQ75R060M1H'])
Matrix_Sha			=	copy.deepcopy(Switches['AIMDQ75R060M1H'])													#*	node h <- phase a (pair Sha/Sah)
Matrix_Sah			=	copy.deepcopy(Switches['AIMDQ75R060M1H'])
Matrix_Shb			=	copy.deepcopy(Switches['AIMDQ75R060M1H'])													#*	node h <- phase b (pair Shb/Sbh)
Matrix_Sbh			=	copy.deepcopy(Switches['AIMDQ75R060M1H'])
Matrix_Shc			=	copy.deepcopy(Switches['AIMDQ75R060M1H'])													#*	node h <- phase c (pair Shc/Sch)
Matrix_Sch			=	copy.deepcopy(Switches['AIMDQ75R060M1H'])

#! DAB Tank, Transformer & Secondary Full-Bridge
#?----------------------------------------------------------------------------------------------------------------------------------------------------------------------

Lr					=	{																							#*	DAB energy-transfer inductance (ideal model)
						'L'				: 19e-6																		#?	series inductance (external + transformer leakage)
						}

Lr_choke			=	copy.deepcopy(Mags['Fastron_1R8'])															#*	DAB inductor (library: Magnetics/Chokes/DC Choke), loss tables are placeholders from Fastron_1R8
Lr_choke['Config']	=	1																							#	1->constant inductance
Lr_choke['L']		=	Lr['L']
Lr_choke['R']		=	0
Lr_choke['C']		=	0
Lr_choke['Rp']		=	'inf'

Trafo				=	{																							#*	main transformer (ideal model)
						'Np'			: 27			,															#?	number of primary windings
						'Ns'			: 11			,															#?	number of secondary windings
						'Lm'			: 2e-3																		#?	magnetizing inductance primary-reflected
						}

Trafo_lib			=	copy.deepcopy(Mags['Cyntec_C20_Trafo'])														#*	main transformer (library: Magnetics/Transformers/Transformer), loss tables are placeholders from Cyntec_C20
Trafo_lib['Config']	=	1																							#	1->ideal electrical model
Trafo_lib['Np']		=	Trafo['Np']
Trafo_lib['Ns']		=	Trafo['Ns']
Trafo_lib['Lm']		=	Trafo['Lm']
Trafo_lib['Lkp']	=	0																							#	set to Lr['L'] to put Lr into the transformer leakage and drop Lr_choke
Trafo_lib['Lks']	=	0
Trafo_lib['Rpri']	=	0
Trafo_lib['Rsec']	=	0
Trafo_lib['Rm']		=	'inf'
Trafo_lib['Cp']		=	0
Trafo_lib['Cs']		=	0
Trafo_lib['Cm']		=	0

Secondary			=	{																							#*	secondary full-bridge (ideal model)
						'Ron'			: 0.0																		#?	on-resistance of the ideal MOSFETs
						}

Secondary_Spj		=	copy.deepcopy(Switches['AIMDQ75R060M1H'])													#*	leg j high side
Secondary_Sjn		=	copy.deepcopy(Switches['AIMDQ75R060M1H'])													#*	leg j low side
Secondary_Spk		=	copy.deepcopy(Switches['AIMDQ75R060M1H'])													#*	leg k high side
Secondary_Skn		=	copy.deepcopy(Switches['AIMDQ75R060M1H'])													#*	leg k low side

#! Output Capacitor & Load
#?----------------------------------------------------------------------------------------------------------------------------------------------------------------------

Co					=	{																							#*	output capacitor (ideal model)
						'C'				: 200e-6		,															#?	output capacitance
						'Vinit'			: Initials['Vout']															#?	initial output voltage
						}

Co_bank				=	{																							#*	output capacitor (library: Power/Capacitor Bank)
						'Config'		: 1				,															#?	1->capacitor only | 2->include ESR | 3->include ESR & ESL | 4->variable capacitor | 5->pass | 6->short
						'Csingle'		: Co['C']		,															#?	single capacitor value
						'Rsingle'		: 0				,															#?	ESR of single capacitor
						'Lsingle'		: 0				,															#?	ESL of single capacitor
						'Rleak'			: 'inf'			,															#?	insulation resistance of single capacitor
						'nPar'			: 1				,															#?	number of parallel connections
						'nSer'			: 1				,															#?	number of series connections
						'Vinit'			: Co['Vinit']	,															#?	capacitor initial voltage
						'Rd'			: 'inf'																		#?	parallel discharge resistor
						}

Load				=	{																							#*	output load (ideal model)
						'R'				: 14.5																		#?	load resistance
						}

Load_lib			=	{																							#*	output load (library: Power/Load)
						'Config'		: 4				,															#?	1->variable ohmic-inductive | 2->variable ohmic | 3->variable current | 4->constant resistance | 5->constant current | 6->Pass
						'Rconfig'		: 2				,															#?	variable resistance configuration, 1->voltage-source implementation | 2->current-source implementation
						'Type'			: 1				,															#?	1->ohmic load | 2->current load | 3->power load | 4->pass
						'R_L'			: Load['R']		,															#?	resistive-load model
						'I_L'			: Control['Targets']['Iout']	,											#?	current-load model
						'L_L'			: 0				,															#?	inductive load model
						'Vvec'			: [0,0]			,															#?	power load voltage vector
						'Rvec'			: [0,0]			,															#?	resistive-load vector
						'Ivec'			: [0,0]			,															#?	current-load vector
						'Pload'			: Control['Targets']['Pout']	,											#?	constant power load
						'OutLen'		: [1,1]			,															#?	number of repetition of each load point
						'slpPos'		: 0				,															#?	positive current change slope
						'slpNeg'		: 0				,															#?	negative current change slope
						'Td'			: 0				,															#?	load time delay
						'Tau'			: 0				,															#?	time-constant of the dynamic load changes
						'Tsim'			: simParams['tSim']															#?	simulation time that the load vectors is calculated with
						}

HVS					= 	{																							#*	HV battery instead of the resistive load (library: Power/HV Storage)
						'Config'		: 3				,															#?	1->complex | 2->simple | 3->disable
						'Rcell'			: 3.3e-3		,															#?	single-cell resistance
						'Lcell'			: 0				,															#?	single-cell inductance
						'Cell'			:	{																		#!	battery cell parameters
											'Model'		: copy.deepcopy(Battery['CAMEL_230906_warm_BOL'])	,		#?	cell electrical parameters
											'Ts'		: -1		,												#?	sample time of cell model spliting, 0 for no delay, -1 for inherited
											'InitSoC'	: 0.5		,												#?	initial state of charge of cells
											'RsConfig'	: 1			,												#?	variable resistor config, 1->VS model | 2->IS Model
											'nParallel'	: 5			,												#?	number of parallel cells
											'nSeries'	: 124		,												#?	number of series cells
											'Temp'		: 25														#?	initial battery temperature
											}
						}

#! Sensors
#?----------------------------------------------------------------------------------------------------------------------------------------------------------------------

HV_voltageSense		=	copy.deepcopy(Sensors['SI8932D'])															#*	output (HV) voltage sensor
HV_currentSense		=	copy.deepcopy(Sensors['ACS724'])															#*	output (HV) current sensor
HV_currentSense['Config']	=	4
HV_currentSense['R']		=	0

#! Thermal Parameters
#?----------------------------------------------------------------------------------------------------------------------------------------------------------------------

Thermal 			=   {																							#* 	thermal conditions
						'Tinit'			: 35			,															#?	initial temperature of semiconductors and heatsinks
						'Tjmax'			: 175			,															#?	maximum junction temperature for semiconductor switches
						'Tjmin'			: -55			,															#?	minimum junction temperature for semiconductor switches
						'Twater'		: 35																		#?	coolant water temperature
						}

#!  simulation, analysis and solver settings & parameterizations
#?----------------------------------------------------------------------------------------------------------------------------------------------------------------------

SolverOpts			= 	{																							#*	solver settings parameters for simulations
						'Solver'				: 'auto'				,											#?	auto, dopri, radau, sdirk, esdirk (variable-step) or discrete (fixed-step)
						'JacobianComputation'	: 'analytical'			,											#?	analytical or finite differences
						'StartTime'				: 0						,											#?	simulation start time
						'TimeSpan'				: simParams['tSim']		,											#?	simulation time span
						'StopTime'				: simParams['tSim']		,											#?	obsolete, kept for old scripts
						'Timeout'				: 0						,											#?	max run time in seconds, 0 disables the timeout
						'MaxStep'				: simParams['Maxstep']	,											#?	maximum step size of the variable-step solvers
						'FixedStep'				: simParams['Fixedstep'],											#?	step size of the fixed-step solver
						'RelTol'				: simParams['RelTol']	,											#?	relative integration tolerance
						'Refine'				: simParams['Refine']												#?	output refine factor
						}

AnalysisOpts		= 	{																							#*	parameters for analyses
						'TimeSpan'				: 1/Grid['f']			,											#?	system period length (one grid period: matrix DAB is periodic at the grid frequency)
						'StartTime'				: 0						,											#?	simulation start time
						'Tolerance'				: 1e-4					,											#?	relative error tolerance of a steady-state analysis
						'MaxIter'				: 20					,											#?	maximum number of iterations of a steady-state analysis
						'JacobianPerturbation'	: 1e-4					,											#?	relative perturbation of the state variables for the Jacobian
						'JacobianCalculation'	: 'fast'				,											#?	full or fast
						'InitCycles'			: 0						,											#?	cycle-by-cycle simulations before the analysis
						'ShowCycles'			: 2						,											#?	steady-state cycles simulated at the end of an analysis
						'FrequencyRange'		: [1, 1e6]				,											#?	perturbation frequency range for small-signal analysis
						'FrequencyScale'		: 'logarithmic'			,											#?	linear or logarithmic
						'AdditionalFreqs'		: []					,											#?	extra sweep frequencies
						'NumPoints'				: 500					,											#?	number of automatically distributed perturbation frequencies
						'Perturbation'			: ''					,											#?	Small Signal Perturbation block path
						'Response'				: ''					,											#?	Small Signal Response block path
						'AmplitudeRange'		: 1e-3					,											#?	ac sweep perturbation amplitude
						'Amplitude'				: 1e-3					,											#?	impulse response perturbation amplitude
						'ShowResults'			: 1																	#?	show a Bode plot after a small-signal analysis
						}

#!  assemble all parameters to be transferred to the PLECS model
#?----------------------------------------------------------------------------------------------------------------------------------------------------------------------

Common 				= 	{
						'simParams'		:	simParams		,
						'Probes'		:	Probes			,
						'ToFile'		:	ToFile			,
						'MCU'			:	MCU				,
						'PWM'			:	PWM				,
						'Initials'		:	Initials		,
						'Protection'	:	Protection		,
						'Thermal'		:	Thermal
						}

OBC_param 			= 	{
						#	read by the current ideal model (OBC_param.<x>.<y>)
						'Grid'			:	Grid			,
						'Filter'		:	Filter			,
						'Control'		:	Control			,
						'Matrix'		:	Matrix			,
						'Secondary'		:	Secondary		,
						'Lr'			:	Lr				,
						'Trafo'			:	Trafo			,
						'Co'			:	Co				,
						'Load'			:	Load			,
						#	library-block versions for the CustomLibraries rebuild
						'Lf_choke'		:	Lf_choke		,
						'Cf_bank'		:	Cf_bank			,
						'Matrix_Sga'	:	Matrix_Sga		,
						'Matrix_Sag'	:	Matrix_Sag		,
						'Matrix_Sgb'	:	Matrix_Sgb		,
						'Matrix_Sbg'	:	Matrix_Sbg		,
						'Matrix_Sgc'	:	Matrix_Sgc		,
						'Matrix_Scg'	:	Matrix_Scg		,
						'Matrix_Sha'	:	Matrix_Sha		,
						'Matrix_Sah'	:	Matrix_Sah		,
						'Matrix_Shb'	:	Matrix_Shb		,
						'Matrix_Sbh'	:	Matrix_Sbh		,
						'Matrix_Shc'	:	Matrix_Shc		,
						'Matrix_Sch'	:	Matrix_Sch		,
						'Lr_choke'		:	Lr_choke		,
						'Trafo_lib'		:	Trafo_lib		,
						'Secondary_Spj'	:	Secondary_Spj	,
						'Secondary_Sjn'	:	Secondary_Sjn	,
						'Secondary_Spk'	:	Secondary_Spk	,
						'Secondary_Skn'	:	Secondary_Skn	,
						'Co_bank'		:	Co_bank			,
						'Load_lib'		:	Load_lib		,
						'HVS'			:	HVS				,
						'HV_voltageSense'	:	HV_voltageSense	,
						'HV_currentSense'	:	HV_currentSense
						}

ModelVars 			= 	{
						'Common'		:	Common			,
						'OBC_param'		:	OBC_param		,
						'AnalysisOpts'	:	AnalysisOpts
						}
