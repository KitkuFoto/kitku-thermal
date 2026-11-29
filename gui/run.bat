@echo off
rem Kitku Thermal - podglad. Uzycie: run.bat [camera:0 ^| mock:sciezka.npz]
if "%~1"=="" (
  python -m kitku_thermal_gui
) else (
  python -m kitku_thermal_gui --source %1
)
