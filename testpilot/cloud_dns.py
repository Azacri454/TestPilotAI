"""Answer only A and AAAA queries with globally routable addresses."""
import socket
import os

from dnslib import A, AAAA, DNSRecord, QTYPE, RCODE, RR
from dnslib.server import BaseResolver, DNSServer

from .cloud import public_address


class Resolver(BaseResolver):
    def resolve(self, request, handler):
        reply = request.reply()
        question = request.q
        if question.qtype not in (QTYPE.A, QTYPE.AAAA):
            return reply
        name = str(question.qname)
        try:
            if upstream := os.getenv("DNS_UPSTREAM"):
                packet = DNSRecord.question(name, QTYPE[question.qtype])
                answer = DNSRecord.parse(packet.send(upstream, timeout=3, ipv6=":" in upstream))
                if answer.header.id != packet.header.id:
                    raise OSError("Invalid DNS response")
                addresses = {str(rr.rdata) for rr in answer.rr if rr.rtype == question.qtype}
                if not addresses:
                    reply.header.rcode = answer.header.rcode
                    return reply
            else:
                addresses = {entry[4][0] for entry in socket.getaddrinfo(name, None, type=socket.SOCK_STREAM)}
        except (OSError, UnicodeError):
            reply.header.rcode = RCODE.NXDOMAIN
            return reply
        model_host = upstream and name == "ollama.railway.internal."
        if not addresses or not model_host and not all(public_address(value) for value in addresses):
            reply.header.rcode = RCODE.REFUSED
            return reply
        for value in sorted(addresses):
            kind, record = (QTYPE.AAAA, AAAA) if ":" in value else (QTYPE.A, A)
            if kind == question.qtype:
                reply.add_answer(RR(question.qname, kind, ttl=15, rdata=record(value)))
        return reply


if __name__ == "__main__":
    resolver = Resolver()
    tcp = DNSServer(resolver, address="127.0.0.1", tcp=True)
    udp = DNSServer(resolver, address="127.0.0.1")
    if os.getuid() == 0:
        os.setgroups([])
        os.setgid(10001)
        os.setuid(10001)
    tcp.start_thread()
    udp.start()
