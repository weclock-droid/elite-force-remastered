@echo off
setlocal
set "ROOT=%~dp0"
if exist "%ROOT%bin\efsp.exe" (
  set "EXE=%ROOT%bin\efsp.exe"
) else (
  set "EXE=%ROOT%AwayTeamEF\build\windows-clang64\efsp.exe"
)
if exist "%ROOT%bin" set "PATH=%ROOT%bin;%PATH%"

"%EXE%" ^
  +set fs_basepath "%ROOT%." ^
  +set com_holomatch 0 ^
  +set r_fbo 1 ^
  +set r_hdr 1 ^
  +set r_bloom 1 ^
  +set r_bloom_threshold 0.70 ^
  +set r_bloom_intensity 0.22 ^
  +set r_bloom_threshold_mode 2 ^
  +set r_dlightMode 2 ^
  +set r_dlightScale 0.85 ^
  +set r_dlightIntensity 1.0 ^
  +set r_ext_supersample 1 ^
  +set r_ext_multisample 4 ^
  +set r_ext_max_anisotropy 16 ^
  +set r_ext_alpha_to_coverage 1 ^
  +set r_dither 1 ^
  %*
