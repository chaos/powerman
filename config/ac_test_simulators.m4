#
# Look for python, which runs the device simulators used by the test suite.
# Tests that need a simulator are skipped if python is not found, unless
# --enable-test-simulators is given, which makes it a configure error, so
# that tests are not skipped silently in CI or package builds.
#
AC_DEFUN([AC_TEST_SIMULATORS],
[
  AC_ARG_ENABLE([test-simulators],
    AS_HELP_STRING([--enable-test-simulators],
                   [Require python for test suite device simulators]),
    [],
    [enable_test_simulators=no])
  # Keep this requirement in sync with the PYSIM check in
  # t/sharness.d/powerman.sh, which tests the same thing at runtime.
  AM_PATH_PYTHON([3.6], [], [:])
  AS_IF([test "x$enable_test_simulators" = "xyes" && test "x$PYTHON" = "x:"], [
    AC_MSG_ERROR([--enable-test-simulators requires python >= 3.6])
  ])
])
