# Shared by the public build, toolchain probe and release test binaries.
common_cflags="-std=c17 -Wall -Wextra -Wpedantic -Werror -pthread"
# Keep linker flags out of compile-only invocations (Clang treats them as unused).
release_cflags='-O2 -U_FORTIFY_SOURCE -D_FORTIFY_SOURCE=3 -fstack-protector-strong -fstack-clash-protection -fPIE'
release_ldflags='-pie -Wl,-z,relro,-z,now,-z,noexecstack'
