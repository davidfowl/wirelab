"""Attribute collapsed CPU samples to the closest recognized operation."""
import re

# Names describe sampled call paths. Neither time asleep nor kernel CPU can
# be recovered from these stacks. Keep general dispatchers out of hot paths.
FAMILIES = {
    "parse": """wire.bounded_line wire.start_line wire.read_fields wire.parse_field
        wire.one_authority wire.valid_host wire.field wire.fields wire.request_error
        ngx_http_process_request_line ngx_http_process_request_headers
        ngx_http_parse_request_line ngx_http_parse_header_line ngx_http_parse_chunked""",
    "encode": """wire.reply_start wire.encode_response wire.response_plan wire.response_capacity
        wire.append_response_fields wire.response_trailers ngx_http_send_header
        ngx_http_set_etag ngx_http_set_content_type ngx_output_chain""",
    "send": """wire.transmit wire.transmit_pair wire.transmit_from wire.finish_write wire.write_once wire.write_segment
        std.net_send_vectored2_posix_blocking std.os.send_vectored2 std.send_vectored2_flags
        std.send_with_flags ngx_writev ngx_writev_chain ngx_linux_sendfile_chain
        ngx_linux_sendfile ngx_unix_send ngx_http_write_filter send sendto sendmsg writev sendfile""",
    "receive": """std.bytes.net_recv_upto_flags_impl ngx_unix_recv ngx_readv_chain
        ngx_http_read_request_header recv recvfrom recvmsg""",
    "wait": """wire.wait_ready wire.poll_before std.sys.linux_wait std.sys.linux_wait_raw
        epoll_wait epoll_pwait poll ppoll""",
    "sync": """wire.send_job wire.take_job std.rt.native_wait_once
        pthread_mutex_lock pthread_mutex_unlock pthread_cond_wait""",
    "store": """store.handle store.wire_Handler_for_Store ngx_http_static_handler
        ngx_http_dav_handler ngx_open_cached_file ngx_open_and_stat_file ngx_open_file_wrapper""",
    "other": "ngx_http_process_request",
}
_NAMES = {name: family for family, names in FAMILIES.items() for name in names.split()}


def _family(frames):
    # Both dispatchers can be ancestors of the entire request. In particular,
    # epoll dispatch is evidence of polling only without a named callback.
    named = False
    for frame in reversed(frames):
        if re.fullmatch(r"0x[0-9a-fA-F]+", frame):
            continue
        name = frame.removesuffix("[inline]").split("<", 1)[0].removeprefix("blood$")
        name = re.sub(r"_[0-9a-f]{24,}$", "", name.split("$", 1)[0])
        name = name.replace("wire_wire.", "wire.").replace("store_store.", "store.")
        if name in _NAMES:
            return _NAMES[name]
        if name == "ngx_epoll_process_events":
            return "other" if named else "wait"
        if name.startswith("ngx_http_") and name.endswith("_filter"):
            return "encode"
        if name.startswith(("std.sync.", "std.rt.park_", "std.rt.mutex_")):
            return "sync"
        if name.startswith("std.sys.system_wait"):
            return "wait"
        named = True
    return "other"


def summarize(text: str) -> dict[str, int]:
    """Read google-pprof --collapsed --functions for the native store profiles."""
    totals = dict.fromkeys(FAMILIES, 0)
    if not text:
        raise ValueError("empty profile")
    for i, line in enumerate(text.splitlines(), 1):
        stack, _, count = line.rpartition(" ")
        if not re.fullmatch(r"[1-9][0-9]*", count) or not re.fullmatch(r"[^;\s]+(?:;[^;\s]+)*", stack):
            raise ValueError(f"invalid collapsed profile at line {i}")
        totals[_family(stack.split(";"))] += int(count)
    return totals
