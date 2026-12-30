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
