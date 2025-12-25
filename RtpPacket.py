import sys
from time import time
HEADER_SIZE = 12
EXTENSION_SIZE = 4

class RtpPacket:	
	header = bytearray(HEADER_SIZE)
	extension_header = None
	
	def __init__(self):
		pass
		
	def encode(self, version, padding, extension, cc, seqnum, marker, pt, ssrc, payload, frag_offset=0, frag_total=1):
		timestamp = int(time()) & 0xFFFFFFFF

		if frag_total > 1:
			extension = 1

		header = bytearray(HEADER_SIZE)

		version = (version & 0x03)
		padding = (1 if padding else 0) & 0x01
		extension = (1 if extension else 0) & 0x01
		cc = cc & 0x0F
		marker = (1 if marker else 0) & 0x01
		pt = pt & 0x7F
		seqnum = seqnum & 0xFFFF
		ssrc = ssrc & 0xFFFFFFFF
		header[0] = (version << 6) | (padding << 5) | (extension << 4) | cc

		# Byte 1: M(1) | PT(7)
		header[1] = (marker << 7) | (pt & 0x7F)

		# Bytes 2-3: sequence number (big-endian)
		header[2] = (seqnum >> 8) & 0xFF
		header[3] = seqnum & 0xFF

		# Bytes 4-7: timestamp (big-endian)
		header[4] = (timestamp >> 24) & 0xFF
		header[5] = (timestamp >> 16) & 0xFF
		header[6] = (timestamp >> 8) & 0xFF
		header[7] = timestamp & 0xFF

		# Bytes 8-11: SSRC (big-endian)
		header[8]  = (ssrc >> 24) & 0xFF
		header[9]  = (ssrc >> 16) & 0xFF
		header[10] = (ssrc >> 8) & 0xFF
		header[11] = ssrc & 0xFF

		# Extension header for fragmentation (if needed)
		if extension:
			ext_header = bytearray(EXTENSION_SIZE)
			# Byte 0-1: Fragment offset
			ext_header[0] = (frag_offset >> 8) & 0xFF
			ext_header[1] = frag_offset & 0xFF
			# Byte 2-3: Total fragments
			ext_header[2] = (frag_total >> 8) & 0xFF
			ext_header[3] = frag_total & 0xFF
			self.extension_header = ext_header
		else:
			self.extension_header = None

		# Attach header and payload to the object
		self.header = header
		# Ensure payload is bytes/bytearray
		self.payload = payload if isinstance(payload, (bytes, bytearray)) else bytes(payload)
		
	def decode(self, byteStream):
		self.header = bytearray(byteStream[:HEADER_SIZE])
		has_extension = (self.header[0] & 0x10) != 0
		if has_extension and len(byteStream) >= HEADER_SIZE + EXTENSION_SIZE:
			self.extension_header = bytearray(byteStream[HEADER_SIZE:HEADER_SIZE + EXTENSION_SIZE])
			self.payload = byteStream[HEADER_SIZE + EXTENSION_SIZE:]
		else:
			self.extension_header = None
			self.payload = byteStream[HEADER_SIZE:]
	
	def version(self):
		return int(self.header[0] >> 6)
	
	def seqNum(self):
		seqNum = self.header[2] << 8 | self.header[3]
		return int(seqNum)
	
	def timestamp(self):
		timestamp = self.header[4] << 24 | self.header[5] << 16 | self.header[6] << 8 | self.header[7]
		return int(timestamp)
	
	def payloadType(self):
		pt = self.header[1] & 127
		return int(pt)
	
	def marker(self):
		return (self.header[1] >> 7) & 0x01
	
	def getFragmentInfo(self):
		if self.extension_header and len(self.extension_header) >= EXTENSION_SIZE:
			frag_offset = (self.extension_header[0] << 8) | self.extension_header[1]
			frag_total = (self.extension_header[2] << 8) | self.extension_header[3]
			return (frag_offset, frag_total)
		return (0, 1)
	
	def getPayload(self):
		return self.payload
		
	def getPacket(self):
		if self.extension_header:
			return self.header + self.extension_header + self.payload
		return self.header + self.payload
