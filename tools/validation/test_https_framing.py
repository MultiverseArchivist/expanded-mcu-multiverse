"""The test HTTPS server refuses malformed or ambiguous requests. Offline only."""
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import http.client
import http.server
import qualification_https as tls

class Framing(unittest.TestCase):
    def run_guard(self, rows, verb='GET'):
        with TemporaryDirectory() as d:
            Path(d,'index.html').write_text('synthetic')
            h=object.__new__(tls.BoundHandler)
            h.headers=http.client.parse_headers(BytesIO(('Host: 127.0.0.1:1234\r\n'+''.join(k+': '+v+'\r\n' for k,v in rows)+'\r\n').encode()))
            h.server=SimpleNamespace(server_port=1234)
            h.path='/index.html'; h.directory=d; h.send_error=Mock()
            with patch.object(http.server.SimpleHTTPRequestHandler,'do_'+verb) as action:
                getattr(h,'do_'+verb)()
                return action.call_count,h.send_error.call_args_list
    def test_valid_get_head(self):
        for verb in ('GET','HEAD'):
            for rows in ([],[('Content-Length','0')]):
                with self.subTest(verb=verb,rows=rows):
                    self.assertEqual(self.run_guard(rows,verb),(1,[]))
    def test_duplicate_lengths_both_orderings(self):
        for values in [('0','9'),('9','0'),('0','0'),('0',''),('','0')]:
            for verb in ('GET','HEAD'):
                with self.subTest(values=values,verb=verb):
                    calls,errors=self.run_guard([('Content-Length',values[0]),('cOnTeNt-LeNgTh',values[1])],verb)
                    self.assertEqual(calls,0);self.assertEqual(errors[0].args,(403,))
    def test_any_transfer_encoding(self):
        for vals in [('',),('chunked',),('','chunked'),('chunked',''),('',''),('identity',)]:
            for verb in ('GET','HEAD'):
                with self.subTest(vals=vals,verb=verb):
                    calls,errors=self.run_guard([('Transfer-Encoding',v) for v in vals],verb)
                    self.assertEqual(calls,0);self.assertEqual(errors[0].args,(403,))
    def test_malformed_single_length(self):
        for v in ('','00','+0','-0','0, 0','0 ','9','0\r\n 0'):
            with self.subTest(v=v):
                calls,errors=self.run_guard([('Content-Length',v)])
                self.assertEqual(calls,0);self.assertEqual(errors[0].args,(403,))
    def test_malformed_header_population(self):
        for rows in ([('Transfer-Encoding ','chunked')],[('Content-Length ','9')],[('Invalid Header','value'),('Transfer-Encoding','chunked')]):
            calls,errors=self.run_guard(rows);self.assertEqual(calls,0);self.assertEqual(errors[0].args,(403,))
    def test_mixed_framing(self):
        for rows in ([('Transfer-Encoding',''),('Content-Length','0')],[('Content-Length','0'),('Transfer-Encoding','chunked')]):
            calls,errors=self.run_guard(rows);self.assertEqual(calls,0);self.assertEqual(errors[0].args,(403,))

if __name__=='__main__':unittest.main(verbosity=2)
