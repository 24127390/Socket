class VideoStream:
	def __init__(self, filename):
		self.filename = filename
		try:
			self.file = open(filename, 'rb')
		except:
			raise IOError
		self.frameNum = 0
		
		first_bytes = self.file.read(5)
		self.file.seek(0)
		
		try:
			int(first_bytes.decode('ascii'))
			self.is_hd_format = False
			print(f"Standard format")
		except:
			self.is_hd_format = True
			print(f"HD format")
		
	def nextFrame(self):
		if self.is_hd_format:
			return self._read_jpeg_frame()
		else:
			data = self.file.read(5)
			if data: 
				framelength = int(data)
				data = self.file.read(framelength)
				self.frameNum += 1
				return data
			return None
	
	def _read_jpeg_frame(self):
		frame_data = bytearray()
		byte1 = self.file.read(1)
		if not byte1:
			return None
		while byte1:
			byte2 = self.file.read(1)
			if not byte2:
				return None
			if byte1[0] == 0xFF and byte2[0] == 0xD8:
				frame_data.extend(byte1)
				frame_data.extend(byte2)
				break
			byte1 = byte2
		
		if not frame_data:
			return None
		
		while True:
			byte = self.file.read(1)
			if not byte:
				break
			
			frame_data.append(byte[0])
			
			if len(frame_data) >= 2 and frame_data[-2] == 0xFF and frame_data[-1] == 0xD9:
				
				self.frameNum += 1
				return bytes(frame_data)
		
		
		if len(frame_data) > 2:
			self.frameNum += 1
			return bytes(frame_data)
		
		return None
		
	def frameNbr(self):
		return self.frameNum