//! Linux x86-64 rustc compatibility bindings. Native Rattle uses std::os::linux.
unsafe extern "C" {
    fn fcntl(fd: i32, op: i32, ...) -> i32;
    fn poll(fds: *mut u8, count: usize, timeout: i32) -> i32;
}
pub fn fcntl_getfl(fd: u32, op: u32) -> isize {
    // SAFETY: F_GETFL takes only these two integers.
    unsafe { fcntl(fd as i32, op as i32) as isize }
}
pub fn wait(entry: &mut [u8; 8], millis: u32) -> isize {
    // SAFETY: a single initialized Linux pollfd, live for the call.
    unsafe { poll(entry.as_mut_ptr(), 1, millis as i32) as isize }
}
