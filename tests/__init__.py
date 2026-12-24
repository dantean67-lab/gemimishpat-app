"""Unit tests never use the network: any attempt fails here, instead of passing by luck."""

import socket


def _blocked(*args, **kwargs):
    raise AssertionError("a unit test tried to use the network")


socket.getaddrinfo = _blocked
socket.create_connection = _blocked
