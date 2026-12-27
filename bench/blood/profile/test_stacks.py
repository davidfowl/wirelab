import unittest

from .stacks import summarize


class Stacks(unittest.TestCase):
    def test_nested_dispatch(self):
        loop = "ngx_epoll_process_events<00ac>"
        parse = loop + ";ngx_http_process_request_line;ngx_http_process_request_headers"
        handle = parse + ";ngx_http_process_request;ngx_http_static_handler"
        output = handle + ";ngx_http_send_header;ngx_http_chunked_header_filter"
        text = f"""{loop};0x123 2
{loop};ngx_http_keepalive_handler 1
{parse} 3
{parse};ngx_unix_recv 5
{parse};ngx_http_process_request;ngx_http_finalize_request 7
{handle};ngx_open_cached_file 11
{output};ngx_sprintf 13
{output};ngx_http_write_filter;ngx_linux_sendfile_chain;ngx_writev;0x123 17
"""
        self.assertEqual(summarize(text), dict(parse=3, encode=13, send=17, receive=5,
                                             wait=2, sync=0, store=11, other=8))

    def test_blood(self):
        suffix = "_" + "a"*40 + "$" + "b"*32 + "<0000>[inline]"
        text = f"""store.main;blood$wire_wire.read_fields{suffix};wire.parse_field 2
store.main;wire.encode_response;std.bytes.Bytes.grow 3
wire.transmit_pair;blood$std.os.send_vectored2{suffix};0x987 29
wire.transmit_from;blood$std.send_with_flags{suffix};0x123 5
blood$std.bytes.net_recv_upto_flags_impl{suffix} 7
std.sys.system_wait_sliced;std.sys.linux_wait_raw 11
wire.send_job;std.sync.chan_try_send_locked 13
std.sync.Channel.recv;std.rt.park_point 17
blood$store_store.wire_Handler_for_Store{suffix} 19
store.main;/local/path/ngx_writev;0x123 23"""
        self.assertEqual(summarize(text), dict(parse=2, encode=3, send=34, receive=7,
                                             wait=11, sync=30, store=19, other=23))

    def test_invalid(self):
        for text in ("", "x 0", "x -1", "x 1.5", "x", "x;;y 2", ";x 2", " 2",
                     "x 3\n\ny 4", "x 1 2", "x 1\nprivate invalid"):
            with self.subTest(text=text), self.assertRaises(ValueError) as error:
                summarize(text)
            self.assertNotIn("private", str(error.exception))
