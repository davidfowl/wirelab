// Generated from lean/Capability.lean. Columns are supported and unsupported.
use crate::policy::Mode;
pub fn request_error(mode: Mode, unsupported: bool) -> usize {
    [0, 400, 0, 400, 0, 501, 400, 400, 400, 400, 400, 400][mode as usize * 2 + unsupported as usize]
}
