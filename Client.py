from tkinter import *
import tkinter.messagebox
from tkinter import ttk
from PIL import Image, ImageTk
import socket, threading, sys, traceback, os, queue, io, time

from RtpPacket import RtpPacket

CACHE_FILE_NAME = "cache-"
CACHE_FILE_EXT = ".jpg"

class Client:
	INIT = 0
	READY = 1
	PLAYING = 2
	state = INIT
	
	SETUP = 0
	PLAY = 1
	PAUSE = 2
	TEARDOWN = 3
	
	PREBUFFER = 40
	def __init__(self, master, serveraddr, serverport, rtpport, filename):
		self.master = master
		self.master.protocol("WM_DELETE_WINDOW", self.handler)
		self.createWidgets()

		self.buffer = queue.Queue(maxsize=1000)
		self.fragment_buffer = {}
		self.fragment_totals = {}  
		self.stats = {
			'received_packets': 0,
			'received_bytes': 0,
			'lost_packets': 0,
			'complete_frames': 0,
			'incomplete_frames': 0,
			'last_seq': -1,
			'start_time': None
		}
		self.serverAddr = serveraddr
		self.serverPort = int(serverport)
		self.rtpPort = int(rtpport)
		self.fileName = filename
		if 'HD' in filename.upper() or 'hd' in filename:
			self.playback_fps = 25
			print(f"HD video -> 25fps")
		else:
			self.playback_fps = 30
			print(f"Standard video -> 30fps")

		self.rtspSeq = 0
		self.sessionId = 0
		self.requestSent = -1
		self.teardownAcked = 0
		self.frameNbr = 0

		self.rtspSocket = None
		self.rtpSocket = None
		self.receiverThread = None
		self.receiverStop = threading.Event()
		self.playThread = None
		self.playStop = threading.Event()
		self.frames_played = 0
		self.connectToServer()
		
	def createWidgets(self):
		self.master.minsize(300, 200)
		self.master.geometry("500x400")
		
		self.master.grid_rowconfigure(0, weight=1)
		self.master.grid_columnconfigure(0, weight=1)
		self.master.grid_columnconfigure(1, weight=1)
		self.master.grid_columnconfigure(2, weight=1)
		self.master.grid_columnconfigure(3, weight=1)
		
		self.setup = Button(self.master, width=20, padx=3, pady=3)
		self.setup["text"] = "Setup"
		self.setup["command"] = self.setupMovie
		self.setup.grid(row=1, column=0, padx=2, pady=2)
		
		self.start = Button(self.master, width=20, padx=3, pady=3)
		self.start["text"] = "Play"
		self.start["command"] = self.playMovie
		self.start.grid(row=1, column=1, padx=2, pady=2)
		self.start.config(state=DISABLED)
		
		self.pause = Button(self.master, width=20, padx=3, pady=3)
		self.pause["text"] = "Pause"
		self.pause["command"] = self.pauseMovie
		self.pause.grid(row=1, column=2, padx=2, pady=2)
		self.pause.config(state=DISABLED)
		
		self.teardown = Button(self.master, width=20, padx=3, pady=3)
		self.teardown["text"] = "Teardown"
		self.teardown["command"] =  self.exitClient
		self.teardown.grid(row=1, column=3, padx=2, pady=2)
		self.teardown.config(state=DISABLED)
		
		self.label = Label(self.master, bg='black')
		self.label.grid(row=0, column=0, columnspan=4, sticky=W+E+N+S, padx=5, pady=5)
		
		self.current_frame_data = None
		self.label.bind('<Configure>', self._on_label_resize)

		self.total_frames = 1000
		self.buffered_frames = 0
		self.played_frames = 0
		self.bar_height = 20
		self.bar_canvas = Canvas(self.master, height=self.bar_height, bg='white')
		self.bar_canvas.grid(row=2, column=0, columnspan=4, pady=10, padx=5, sticky=W+E)
		self.bar_label = Label(self.master, text="Buffer: xám | Playback: đỏ")
		self.bar_label.grid(row=3, column=0, columnspan=4)
		
		self.stats_label = Label(self.master, text="Statistics: --", font=("Arial", 9))
		self.stats_label.grid(row=4, column=0, columnspan=4, pady=5)

	def setupMovie(self):
		if self.state == self.INIT:
			self.sendRtspRequest(self.SETUP)
			def auto_prebuffer():
				while not self.rtpSocket or not self.receiverThread:
					time.sleep(0.05)
				self.sendRtspRequest(self.PLAY)
				if 'HD' not in self.fileName.upper() and 'hd' not in self.fileName:
					while self.buffer.qsize() < self.PREBUFFER:
						time.sleep(0.05)
					self.sendRtspRequest(self.PAUSE)
				self.master.after(0, self._set_ready_ui)
			threading.Thread(target=auto_prebuffer, daemon=True).start()

	def exitClient(self):
		self.sendRtspRequest(self.TEARDOWN)
		try:
			self.receiverStop.set()
			self.playStop.set()
			if self.rtpSocket:
				self.rtpSocket.close()
			if self.rtspSocket:
				self.rtspSocket.close()
		except:
			pass

		try:
			self.master.destroy()
		except:
			pass

		try:
			os.remove(CACHE_FILE_NAME + str(self.sessionId) + CACHE_FILE_EXT)
		except:
			pass

	def pauseMovie(self):
		if self.state == self.PLAYING:
			self.sendRtspRequest(self.PAUSE)
			self.playStop.set()
			self.pause.config(state=DISABLED)
			self.start.config(state=NORMAL)

	def playMovie(self):
		if self.state == self.READY:
			self.playStop.clear()
			self.playThread = threading.Thread(target=self.playFromBuffer, daemon=True)
			self.playThread.start()

			self.sendRtspRequest(self.PLAY)

			self.pause.config(state=NORMAL)
			self.start.config(state=DISABLED)

	def prebuffer_waiter(self):
		start = time.time()
		timeout = 20.0
		while time.time() - start < timeout:
			if self.buffer.qsize() >= self.PREBUFFER:
				self.master.after(0, self._set_ready_ui)
				return
			time.sleep(0.03)
		if self.buffer.qsize() > 0:
			self.master.after(0, self._set_ready_ui)

	def _set_ready_ui(self):
		self.state = self.READY
		self.start.config(state=NORMAL)
		self.teardown.config(state=NORMAL)

	def rtp_receiver_loop(self):
		pkt = RtpPacket()
		if self.stats['start_time'] is None:
			self.stats['start_time'] = time.time()
			
		while not self.receiverStop.is_set():
			try:
				data, addr = self.rtpSocket.recvfrom(65536)
				if not data:
					continue
					
				try:
					pkt.decode(data)
				except Exception:
					continue
				
				self.stats['received_packets'] += 1
				self.stats['received_bytes'] += len(data)
				
				curr_seq = pkt.seqNum()
				if self.stats['last_seq'] != -1:
					expected_seq = (self.stats['last_seq'] + 1) & 0xFFFF
					if curr_seq != expected_seq:
						if curr_seq > expected_seq:
							lost = curr_seq - expected_seq
						else:
							lost = (0xFFFF - expected_seq) + curr_seq + 1
						self.stats['lost_packets'] += lost
				self.stats['last_seq'] = curr_seq
				
				frag_offset, frag_total = pkt.getFragmentInfo()
				frame_num = curr_seq // 1000
				
				if frag_total > 1:
					if frame_num not in self.fragment_buffer:
						self.fragment_buffer[frame_num] = {}
						self.fragment_totals[frame_num] = frag_total
					
					self.fragment_buffer[frame_num][frag_offset] = pkt.getPayload()
					
					if len(self.fragment_buffer[frame_num]) == frag_total:
						frame_data = bytearray()
						for i in range(frag_total):
							if i in self.fragment_buffer[frame_num]:
								frame_data.extend(self.fragment_buffer[frame_num][i])
							else:
								break
						else:
							frame = bytes(frame_data)
							try:
								self.buffer.put(frame, block=False)
								self.buffered_frames += 1
								self.stats['complete_frames'] += 1
							except queue.Full:
								try:
									_ = self.buffer.get(block=False)
									self.buffer.put(frame, block=False)
									self.buffered_frames += 1
									self.stats['complete_frames'] += 1
								except:
									pass
						
							del self.fragment_buffer[frame_num]
							del self.fragment_totals[frame_num]
							self.master.after(0, self.update_statistics)
					

					to_remove = [fn for fn in self.fragment_buffer.keys() if fn < frame_num - 100]
					for fn in to_remove:
						self.stats['incomplete_frames'] += 1
						del self.fragment_buffer[fn]
						if fn in self.fragment_totals:
							del self.fragment_totals[fn]
				else:
					frame = pkt.getPayload()
					try:
						self.buffer.put(frame, block=False)
						self.buffered_frames += 1
						self.stats['complete_frames'] += 1
					except queue.Full:
							try:
								_ = self.buffer.get(block=False)
								self.buffer.put(frame, block=False)
								self.buffered_frames += 1
								self.stats['complete_frames'] += 1
							except:
								pass
					
					if self.stats['received_packets'] % 50 == 0:
						self.master.after(0, self.update_statistics)
				
				self.master.after(0, self.update_bar_canvas)
				
			except socket.timeout:
				continue
			except Exception:
				break

	def playFromBuffer(self):
		self.state = self.PLAYING
		while not self.playStop.is_set() and self.state == self.PLAYING:
			try:
				frame = self.buffer.get(timeout=1.0)
			except queue.Empty:
				time.sleep(0.02)
				continue

			try:
				image = Image.open(io.BytesIO(frame))
				self.current_frame_data = image
				resized_image = self._resize_to_label(image)
				photo = ImageTk.PhotoImage(resized_image)
				self.master.after(0, lambda p=photo: self._update_label_photo(p))
			except Exception:
				continue

			self.frames_played += 1
			self.played_frames += 1
			print(f"Seq: {self.frames_played}")
			self.master.after(0, self.update_bar_canvas)
			time.sleep(1/self.playback_fps)

		self.playStop.set()
		self.master.after(0, lambda: (self.pause.config(state=DISABLED), self.start.config(state=NORMAL)))

	def update_bar_canvas(self):
		self.bar_canvas.delete("all")
		bar_width = self.bar_canvas.winfo_width()
		if bar_width <= 1:
			bar_width = 480
		buffer_w = int(bar_width * self.buffered_frames / self.total_frames)
		play_w = int(bar_width * self.played_frames / self.total_frames)
		self.bar_canvas.create_rectangle(0, 0, buffer_w, self.bar_height, fill="#cccccc", outline="")
		self.bar_canvas.create_rectangle(0, 0, play_w, self.bar_height, fill="#ff3333", outline="")
	
	def update_statistics(self):
		elapsed = time.time() - self.stats['start_time'] if self.stats['start_time'] else 1
		bandwidth_mbps = (self.stats['received_bytes'] * 8) / (elapsed * 1_000_000)
		
		stats_text = (f"Bandwidth: {bandwidth_mbps:.2f} Mbps | "
		              f"Frames: {self.stats['complete_frames']}")
		self.stats_label.config(text=stats_text)

	def _resize_to_label(self, image):
		label_width = self.label.winfo_width()
		label_height = self.label.winfo_height()
		
		if label_width <= 1 or label_height <= 1:
			label_width = 800
			label_height = 450
		
		original_width, original_height = image.size
		width_ratio = label_width / original_width
		height_ratio = label_height / original_height
		scale_ratio = min(width_ratio, height_ratio)
		new_width = int(original_width * scale_ratio)
		new_height = int(original_height * scale_ratio)
		resized_image = image.resize((new_width, new_height), Image.LANCZOS)
		return resized_image
	
	def _on_label_resize(self, event):
		if self.current_frame_data is not None:
			try:
				resized_image = self._resize_to_label(self.current_frame_data)
				photo = ImageTk.PhotoImage(resized_image)
				self.label.configure(image=photo)
				self.label.image = photo
			except:
				pass

	def _update_label_photo(self, photo):
		self.label.configure(image=photo)
		self.label.image = photo

	def listenRtp(self):
		pass
	
	def writeFrame(self, data):
		cachename = CACHE_FILE_NAME + str(self.sessionId) + CACHE_FILE_EXT
		with open(cachename, "wb") as file:
			file.write(data)
		return cachename
	
	def updateMovie(self, imageFile):
		photo = ImageTk.PhotoImage(Image.open(imageFile))
		self.label.configure(image = photo, height=288) 
		self.label.image = photo
		
	def connectToServer(self):
		self.rtspSocket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
		try:
			self.rtspSocket.connect((self.serverAddr, self.serverPort))
		except Exception:
			tkinter.messagebox.showwarning('Connection Failed', 'Connection to \'%s\' failed.' %self.serverAddr)

	def sendRtspRequest(self, requestCode):
		if requestCode == self.SETUP and self.state == self.INIT:
			threading.Thread(target=self.recvRtspReply, daemon=True).start()

			self.rtspSeq += 1
			request = (
				f"SETUP {self.fileName} RTSP/1.0\r\n"
				f"CSeq: {self.rtspSeq}\r\n"
				f"Transport: RTP/UDP; client_port= {self.rtpPort}\r\n\r\n"
			)

			self.requestSent = self.SETUP

		elif requestCode == self.PLAY and self.state in (self.READY, self.PLAYING):
			self.rtspSeq += 1
			request = (
				f"PLAY {self.fileName} RTSP/1.0\r\n"
				f"CSeq: {self.rtspSeq}\r\n"
				f"Session: {self.sessionId}\r\n\r\n"
			)

			self.requestSent = self.PLAY

		elif requestCode == self.PAUSE and self.state == self.PLAYING:
			self.rtspSeq += 1

			request = (
				f"PAUSE {self.fileName} RTSP/1.0\r\n"
				f"CSeq: {self.rtspSeq}\r\n"
				f"Session: {self.sessionId}\r\n\r\n"
			)

			self.requestSent = self.PAUSE

		elif requestCode == self.TEARDOWN and not self.state == self.INIT:
			self.rtspSeq += 1
			request = (
				f"TEARDOWN {self.fileName} RTSP/1.0\r\n"
				f"CSeq: {self.rtspSeq}\r\n"
				f"Session: {self.sessionId}\r\n\r\n"
			)
			self.requestSent = self.TEARDOWN
		else:
			return

		try:
			self.rtspSocket.send(request.encode('utf-8'))
		except Exception as e:
			print("Failed to send RTSP request:", e)
			traceback.print_exc()

		print('\nData sent:\n' + request)
	
	def recvRtspReply(self):
		while True:
			try:
				reply = self.rtspSocket.recv(1024)
			except Exception:
				break

			if not reply:
				break

			self.parseRtspReply(reply.decode("utf-8"))
			if self.requestSent == self.TEARDOWN:
				try:
					self.rtspSocket.shutdown(socket.SHUT_RDWR)
					self.rtspSocket.close()
				except:
					pass
				break

	def parseRtspReply(self, data):

		lines = data.split('\n')
		# basic validation
		if len(lines) < 3:
			return
		try:
			seqNum = int(lines[1].split(' ')[1])
		except:
			seqNum = -1
		
		if seqNum == self.rtspSeq:
			try:
				session = int(lines[2].split(' ')[1])
			except:
				session = 0
			if self.sessionId == 0:
				self.sessionId = session
			
			if self.sessionId == session:
				try:
					status_code = int(lines[0].split(' ')[1])
				except:
					status_code = 0

				if status_code == 200:
					if self.requestSent == self.SETUP:
						self.state = self.READY
						self.openRtpPort()

						self.receiverStop.clear()
						self.receiverThread = threading.Thread(target=self.rtp_receiver_loop, daemon=True)
						self.receiverThread.start()

						threading.Thread(target=self.prebuffer_waiter, daemon=True).start()

						self.master.after(0, lambda: self.teardown.config(state=NORMAL))

					elif self.requestSent == self.PLAY:
						self.state = self.PLAYING
						self.master.after(0, lambda: (self.pause.config(state=NORMAL), self.start.config(state=DISABLED)))
					elif self.requestSent == self.PAUSE:
						self.state = self.READY
						self.playStop.set()
						self.master.after(0, lambda: (self.pause.config(state=DISABLED), self.start.config(state=NORMAL)))
					elif self.requestSent == self.TEARDOWN:
						self.state = self.INIT
						self.teardownAcked = 1
						self.receiverStop.set()
						self.playStop.set()
						try:
							if self.rtpSocket:
								self.rtpSocket.close()
						except:
							pass

	def openRtpPort(self):
		self.rtpSocket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
		self.rtpSocket.settimeout(0.5)

		try:
			self.rtpSocket.bind(('', self.rtpPort))
		except Exception as e:
			tkinter.messagebox.showwarning('Unable to Bind', 'Unable to bind PORT=%d' % self.rtpPort)
			print("Failed to bind RTP port:", e)
			traceback.print_exc()

	def handler(self):
		self.pauseMovie()
		if tkinter.messagebox.askokcancel("Quit?", "Are you sure you want to quit?"):
			self.exitClient()
		else: # When the user presses cancel, resume playing.
			self.playMovie()
