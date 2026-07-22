version 17
clear all
set more off
set varabbrev off
set seed 20260722

capture log close _all
capture mkdir "logs"

log using "logs/00_master_environment.log", replace text
display "Stata version: " c(stata_version)
display "Stata flavor: " c(flavor)
display "Operating system: " c(os)
display "Run date: " c(current_date) " " c(current_time)
display "Working directory: " c(pwd)
log close

log using "logs/00_master.log", replace text

* 正式流水线只调用预先存在且通过审计的编号阶段；探索代码不得从这里运行。
local stages ///
    "dofiles/01_clean/01_clean.do" ///
    "dofiles/02_construct/01_construct.do" ///
    "dofiles/03_analysis/01_baseline.do" ///
    "dofiles/04_output/01_tables.do"

foreach stage of local stages {
    capture noisily do "`stage'"
    local stage_rc = _rc
    if `stage_rc' {
        display as error "Formal pipeline failed at `stage' with rc `stage_rc'"
        log close
        exit `stage_rc'
    }
}

log close
