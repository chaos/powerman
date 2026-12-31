##
# Set test prerequisites from the build options that powermand reports.
#
# REDFISHPOWER  redfishpower was configured and built
# HTTPPOWER     httppower was configured and built
# SNMPPOWER     snmppower was configured and built
#
# powermand is rebuilt on every build, so its build options reflect the
# current configuration.  The helper must have been configured: an
# executable left over from an earlier build that was configured with it
# is not enough.  The executable must also be present.
##
get_buildopts() {
	$SHARNESS_BUILD_DIRECTORY/src/powerman/powermand -V 2>/dev/null \
		| sed -n -e 's/^buildopts //p' | sed -e 's/+/ /g'
}
for opt in $(get_buildopts); do
	case "$opt" in
	redfishpower|httppower|snmppower)
		test -x $SHARNESS_BUILD_DIRECTORY/src/$opt/$opt || continue
		;;
	esac
	test_set_prereq $(echo $opt | tr a-z A-Z)
done

##
# Set the PYSIM prerequisite if python >= 3.6 is available to run the
# device simulators, and set $pmsim to the command that runs them.
# configure sets PYTHON to ":" if it found no suitable python.  If PYTHON
# is empty or ":", fall back to python3 from PATH.  The version check
# must match the requirement in config/ac_test_simulators.m4, so the
# fallback never picks up a python that configure would reject.
##
test "$PYTHON" = ":" && PYTHON=
: ${PYTHON:=$(command -v python3)}
if test -n "$PYTHON" \
	&& "$PYTHON" -c 'import sys; sys.exit(sys.version_info < (3, 6))' 2>/dev/null; then
	pmsim="$PYTHON $SHARNESS_TEST_SRCDIR/simulators/pmsim.py"
	test_set_prereq PYSIM
fi
