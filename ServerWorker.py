from random import randint
import sys, traceback, threading, socket, time

from VideoStream import VideoStream
from RtpPacket import RtpPacket

class ServerWorker:
	SETUP = 'SETUP'
	PLAY = 'PLAY'
	PAUSE = 'PAUSE'
	TEARDOWN = 'TEARDOWN'
	
	INIT = 0
	READY = 1
	PLAYING = 2
	state = INIT

	OK_200 = 0
	FILE_NOT_FOUND_404 = 1
	CON_ERR_500 = 2
	
	clientInfo = {}
	
	def __init__(self, clientInfo):
		self.clientInfo = clientInfo
		
	def run(self):
		threading.Thread(target=self.recvRtspRequest).start()
	
	def recvRtspRequest(self):
		connSocket = self.clientInfo['rtspSocket'][0]
		while True:            
			data = connSocket.recv(256)
			if data:
				print("Data received:\n" + data.decode("utf-8"))
				self.processRtspRequest(data.decode("utf-8"))
	
	def processRtspRequest(self, data):
		request = data.split('\n')
		line1 = request[0].split(' ')
		requestType = line1[0]
		filename = line1[1]
		seq = request[1].split(' ')
		if requestType == self.SETUP:
			if self.state == self.INIT:
				# Update state
				print("processing SETUP\n")
				
				try:
					self.clientInfo['videoStream'] = VideoStream(filename)
					self.state = self.READY
				except IOError:
					self.replyRtsp(self.FILE_NOT_FOUND_404, seq[1])
				
				self.clientInfo['session'] = randint(100000, 999999)
				self.replyRtsp(self.OK_200, seq[1])
				self.clientInfo['rtpPort'] = request[2].split(' ')[3] 		
		elif requestType == self.PLAY:
			if self.state == self.READY:
				print("processing PLAY\n")
				self.state = self.PLAYING
				
				# Create a new socket for RTP/UDP
				self.clientInfo["rtpSocket"] = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
				
				self.replyRtsp(self.OK_200, seq[1])
				
				# Create a new thread and start sending RTP packets
				self.clientInfo['event'] = threading.Event()
				self.clientInfo['worker']= threading.Thread(target=self.sendRtp) 
				self.clientInfo['worker'].start()
		
		elif requestType == self.PAUSE:
			if self.state == self.PLAYING:
				print("processing PAUSE\n")
				self.state = self.READY
				self.clientInfo['event'].set()
				self.replyRtsp(self.OK_200, seq[1])
		
		elif requestType == self.TEARDOWN:
			print("processing TEARDOWN\n")
			self.clientInfo['event'].set()
			self.replyRtsp(self.OK_200, seq[1])
			self.clientInfo['rtpSocket'].close()
			
	def sendRtp(self):
		MAX_PAYLOAD_SIZE = 1400
		
		self.clientInfo['rtpSocket'].setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4194304)
		self.clientInfo['rtpSocket'].setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4194304)
		
		first_frame = self.clientInfo['videoStream'].nextFrame()
		if first_frame:
			first_frame_size = len(first_frame)
			self.clientInfo['videoStream'].file.seek(0)
			self.clientInfo['videoStream'].frameNum = 0
			
			if first_frame_size > 50000:
				frame_interval = 0.01
				BATCH_SIZE = 35
				print(f"HD video ({first_frame_size}B) -> 100fps")
			else:
				frame_interval = 0.033
				BATCH_SIZE = 8
				print(f"Standard video ({first_frame_size}B) -> 30fps")
		else:
			frame_interval = 0.05
			BATCH_SIZE = 30
		
		sent_frames = 0
		sent_bytes = 0
		start_time = time.time()
		last_frame_time = time.time()
		packet_batch = []
		
		while True:
			elapsed = time.time() - last_frame_time
			if elapsed < frame_interval:
				time.sleep(frame_interval - elapsed)
			last_frame_time = time.time()
			
			if self.clientInfo['event'].is_set():
				break
			data = self.clientInfo['videoStream'].nextFrame()
			if data: 
				frameNumber = self.clientInfo['videoStream'].frameNbr()
				frame_size = len(data)
				
				try:
					address = self.clientInfo['rtspSocket'][1][0]
					port = int(self.clientInfo['rtpPort'])
					
					if frame_size > MAX_PAYLOAD_SIZE:
						num_fragments = (frame_size + MAX_PAYLOAD_SIZE - 1) // MAX_PAYLOAD_SIZE
						if frameNumber % 100 == 0:
							print(f"Frame {frameNumber}: {frame_size} bytes -> {num_fragments} fragments")
						
						for frag_idx in range(num_fragments):
							offset = frag_idx * MAX_PAYLOAD_SIZE
							frag_data = data[offset:offset + MAX_PAYLOAD_SIZE]
							
							# Create RTP packet for fragment
							packet = self.makeRtp(frag_data, frameNumber, frag_idx, num_fragments)
							packet_batch.append((packet, address, port))
							
							# Send batch when full
							if len(packet_batch) >= BATCH_SIZE:
								for pkt, addr, p in packet_batch:
									self.clientInfo['rtpSocket'].sendto(pkt, (addr, p))
									sent_bytes += len(pkt)
								packet_batch.clear()
							# Minimal delay after batch
							time.sleep(0.0001)
					else:
						# Send as single packet
						packet = self.makeRtp(data, frameNumber, 0, 1)
						packet_batch.append((packet, address, port))
						
					# Send batch when full
					if len(packet_batch) >= BATCH_SIZE:
						for pkt, addr, p in packet_batch:
							self.clientInfo['rtpSocket'].sendto(pkt, (addr, p))
							sent_bytes += len(pkt)
						packet_batch.clear()
						# Minimal delay after batch
						time.sleep(0.0001)
					
					sent_frames += 1
					
					# Print statistics every 500 frames to minimize overhead
					if sent_frames % 500 == 0:
						elapsed = time.time() - start_time
						bandwidth_mbps = (sent_bytes * 8) / (elapsed * 1_000_000)
						print(f"Sent {sent_frames} frames, {sent_bytes} bytes, {bandwidth_mbps:.2f} Mbps")
						
				except Exception as e:
					print(f"Connection Error: {e}")
					
			else:
				# Reached EOF - send remaining batch
				if packet_batch:
					for pkt, addr, p in packet_batch:
						self.clientInfo['rtpSocket'].sendto(pkt, (addr, p))
						sent_bytes += len(pkt)
					packet_batch.clear()
				time.sleep(0.01)
				continue

	def makeRtp(self, payload, frameNbr, frag_offset=0, frag_total=1):
		"""RTP-packetize the video data with fragmentation support."""
		version = 2
		padding = 0
		extension = 0
		cc = 0
		# Marker bit set for last fragment of frame
		marker = 1 if (frag_offset == frag_total - 1) else 0
		pt = 26 # MJPEG type
		# Sequence number includes fragment offset for uniqueness
		seqnum = (frameNbr * 1000 + frag_offset) & 0xFFFF
		ssrc = 0 
		
		rtpPacket = RtpPacket()
		rtpPacket.encode(version, padding, extension, cc, seqnum, marker, pt, ssrc, payload, frag_offset, frag_total)
		
		return rtpPacket.getPacket()
		
	def replyRtsp(self, code, seq):
		"""Send RTSP reply to the client."""
		if code == self.OK_200:
			#print("200 OK")
			reply = 'RTSP/1.0 200 OK\nCSeq: ' + seq + '\nSession: ' + str(self.clientInfo['session'])
			connSocket = self.clientInfo['rtspSocket'][0]
			connSocket.send(reply.encode())
		
		# Error messages
		elif code == self.FILE_NOT_FOUND_404:
			print("404 NOT FOUND")
		elif code == self.CON_ERR_500:
			print("500 CONNECTION ERROR")
