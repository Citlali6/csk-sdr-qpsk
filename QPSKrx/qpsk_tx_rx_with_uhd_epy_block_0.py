"""
Embedded Python Blocks:

Each time this file is saved, GRC will instantiate the first class it finds
to get ports and parameters of your block. The arguments to __init__  will
be the parameters. All of them are required to have default values!
"""

import numpy as np
from gnuradio import gr
import struct
import pmt
import os
import zlib

STREAMING_SENTINEL = 0xFFFFFFFF
FILENAME_METADATA_MAGIC = b"QFN1"


class blk_cal_error(gr.sync_block):  # other base classes are basic_block, decim_block, interp_block
    """Embedded Python Block example - a simple multiply const"""

    def __init__(self, preamble=[], payload_data_len = 36, risks = 0.3, repet = 3, file_name = None, debug = False):  # only default arguments here
        """arguments to this function show up as parameters in GRC"""
        gr.sync_block.__init__(
            self,
            name='cal_error',   # will show up in GRC
            in_sig=[np.int8],
            out_sig=[np.float32]
        )
        # if an attribute with the same name as a parameter is found,
        # a callback is registered (properties work, too).
        self.preamble = preamble
        self.preamble_bits = []
        self.preamble_bits_num = 0
        self.payload_data_len = payload_data_len
        self.total_num = 0
        self.total_error_num = 0
        self.datas_0 = []
        self.datas_1 = []
        self.repet = repet
        self.header_len = 4
        self.datas_one_frame_num = (len(preamble)+(self.header_len+payload_data_len)*repet)*8
        self.debug = debug
        self.risks = risks # 比较头部信息时，出错容忍度(头部需要容错率，不然在有干扰时，头部都无法准确定位了）
        
        self.file_start = 0
        self.total_file_frame_num = 0
        self.file_name = file_name
        self.file = None
        self.open_output_file()
        
        self.file_info_bits = []
        self.file_info_payload_bits = []
        self.file_info_len = 0
        self.file_info_crc = 0
        self.transmitted_file_name = ""
        self.zero_wait = 0 # 基于 0 的行程编码
        self.decoded_frame_count = 0
        self.decoded_frame_count = 0
        self.missing_frame_count = 0
        self.duplicate_frame_count = 0
        self.max_consecutive_missing_frames = 0
        self.recent_frame_records = {}
        self.recent_frame_order = []
        self.recent_frame_limit = 2000
        self.expected_file_len = None
        self.expected_file_crc = None
        self.min_file_info_frames = 8
        self.max_file_info_frames = 256
        self.file_info_candidate = None
        self.file_info_candidate_count = 0
        self.streaming_mode = False
        self._rebuild_frame_config()

        self.message_port_register_in(pmt.intern('reset'))
        self.set_msg_handler(pmt.intern('reset'), self.handle_reset_msg)

    def _rebuild_frame_config(self):
        self.preamble_bits = []
        for byte in self.preamble:
            for i in range(7, -1, -1):
                bit = (byte >> i) & 1
                self.preamble_bits.append(float(bit))
        self.preamble_bits_num = len(self.preamble_bits)
        self.header_bits_num = self.header_len*self.repet*8
        self.datas_one_frame_num = (
            len(self.preamble) + (self.header_len + self.payload_data_len) * self.repet
        ) * 8

    def reset_decode_state(self):
        self.total_num = 0
        self.total_error_num = 0
        self.datas_0 = []
        self.datas_1 = []
        self.file_start = 0
        self.total_file_frame_num = 0
        self.file_info_bits = []
        self.file_info_payload_bits = []
        self.file_info_len = 0
        self.file_info_crc = 0
        self.transmitted_file_name = ""
        self.zero_wait = 0
        self.decoded_frame_count = 0
        self.missing_frame_count = 0
        self.duplicate_frame_count = 0
        self.max_consecutive_missing_frames = 0
        self.recent_frame_records = {}
        self.recent_frame_order = []
        self.file_info_candidate = None
        self.file_info_candidate_count = 0
        self.streaming_mode = False

    def _finalize_streaming_file(self):
        if self.file is not None and not self.file.closed:
            self.file.flush()
        self.file_info_len = self.file.tell() if (self.file and not self.file.closed) else 0
        self.streaming_mode = False

    def configure(self, payload_data_len=None, repet=None, preamble=None):
        if preamble is not None:
            self.preamble = list(preamble)
        if payload_data_len is not None:
            self.payload_data_len = int(payload_data_len)
        if repet is not None:
            self.repet = int(repet)
        self._rebuild_frame_config()
        self.reset_decode_state()

    def set_expected_file_info(self, file_len=None, file_crc=None):
        self.expected_file_len = int(file_len) if file_len is not None else None
        self.expected_file_crc = int(file_crc) & 0xFFFFFFFF if file_crc is not None else None
        self.file_info_candidate = None
        self.file_info_candidate_count = 0

    def _bits_to_bytes(self, bits):
        int_bits = [int(bit) for bit in bits]
        data = bytearray()
        for idx in range(0, len(int_bits), 8):
            if idx + 8 > len(int_bits):
                break
            value = 0
            for bit in int_bits[idx:idx + 8]:
                value = (value << 1) | (bit & 1)
            data.append(value)
        return bytes(data)

    def try_decode_transmitted_file_name(self):
        if self.transmitted_file_name:
            return
        payload_bits_per_header = self.payload_data_len * self.repet * 8
        if payload_bits_per_header <= 0:
            return
        if len(self.file_info_payload_bits) < payload_bits_per_header:
            return
        frame_count = int(len(self.file_info_payload_bits) / payload_bits_per_header)
        if frame_count <= 0:
            return
        if frame_count > self.max_file_info_frames:
            self.file_info_payload_bits = self.file_info_payload_bits[-self.max_file_info_frames * payload_bits_per_header:]
            frame_count = self.max_file_info_frames

        decoded_payload_bits = self.repet_dcode(self.file_info_payload_bits, frame_count)
        payload = self._bits_to_bytes(decoded_payload_bits)
        if len(payload) < 13:
            return
        if payload[8:12] != FILENAME_METADATA_MAGIC:
            return
        name_len = payload[12]
        if name_len <= 0 or 13 + name_len > len(payload):
            return
        try:
            name = payload[13:13 + name_len].decode("utf-8", "ignore").strip()
        except Exception:
            return
        name = os.path.basename(name)
        if name:
            self.transmitted_file_name = name

    def open_output_file(self):
        if not self.file_name:
            self.file = None
            return
        output_dir = os.path.dirname(os.path.abspath(self.file_name))
        if output_dir:
            os.makedirs(output_dir, exist_ok=True)
        self.file = open(self.file_name, "wb")

    def set_file_name(self, file_name):
        self.file_name = file_name
        self.handle_reset_msg(pmt.cons(pmt.PMT_NIL, pmt.from_long(1)))
              
    def handle_reset_msg(self, msg):
        x = pmt.to_python(msg)[1]
        if x == 1:
            self.reset_decode_state()
            try:
                self.file.close()
            except Exception:
                pass
            self.open_output_file()

    def try_decode_file_info(self):
        if self.file_info_len != 0 or len(self.file_info_bits) < 64 or len(self.file_info_bits) % 64 != 0:
            return

        frame_count = int(len(self.file_info_bits) / 64)
        if frame_count > self.max_file_info_frames:
            self.file_info_bits = self.file_info_bits[-self.max_file_info_frames * 64:]
            frame_count = self.max_file_info_frames
        if self.expected_file_len is None and frame_count < self.min_file_info_frames:
            return

        file_info = self.repet_dcode(self.file_info_bits, frame_count)
        file_info_len_bits = ''.join(str(int(bit)) for bit in file_info[0:32])
        file_info_crc_bits = ''.join(str(int(bit)) for bit in file_info[32:64])
        file_info_len = int(file_info_len_bits, 2)
        file_info_crc = int(file_info_crc_bits, 2)
        if not 0 < file_info_len <= 0xFFFFFFFF:
            return
        if self.expected_file_len is not None:
            if file_info_len != self.expected_file_len or file_info_crc != self.expected_file_crc:
                return
        else:
            candidate = (file_info_len, file_info_crc)
            if candidate == self.file_info_candidate:
                self.file_info_candidate_count += 1
            else:
                self.file_info_candidate = candidate
                self.file_info_candidate_count = 1
            if self.file_info_candidate_count < 3:
                return

        self.file_info_len = file_info_len
        self.file_info_crc = file_info_crc
        if file_info_len == STREAMING_SENTINEL:
            self.streaming_mode = True
        else:
            self.try_decode_transmitted_file_name()
        if self.debug == True:
            print(file_info_len_bits,file_info_crc_bits)

    def find_preamble(self, datas):
        #print(datas[0:5])
        #print(self.preamble_bits[0:5])
        #print((datas[0]-0.5)*(self.preamble_bits[0]-0.5))

        # find preamble
        total_num = len(datas)
        #if total_num > self.preamble_bits_num*3:
        #    total_num = self.preamble_bits_num*3
            
        for i in range(total_num - self.preamble_bits_num + 1):
            error_num = 0
            for j in range(self.preamble_bits_num):
                if (datas[i+j]-0.5)*(self.preamble_bits[j]-0.5) < 0:
                    error_num = error_num + 1
                    if error_num >= self.preamble_bits_num*self.risks:
                        break
                        
            if error_num <  self.preamble_bits_num*self.risks:
                return i

        return -1
    
    def repet_dcode(self,datas,repet_num):
        int_datas = [int(bit) for bit in datas]
        datas_len = len(int_datas)
        if datas_len % repet_num != 0:#数据不对，不是整数倍
            print("数据长度不对!!!")
            exit(0)
        else:
            o_datas_len = int(datas_len/repet_num)
            o_datas = [0]*o_datas_len
            for idx in range(o_datas_len):
                zero_num = 0
                for x in range(repet_num):
                    if int_datas[o_datas_len*x+idx] == 0:
                        zero_num += 1
                if repet_num >= 2*zero_num:
                    o_datas[idx] = 1
            return o_datas
                    
    def decode_real_data_bytes(self, real_data_array, zero_wait):
        int_datas = [int(bit) for bit in real_data_array]
        int_datas_num = len(int_datas)
        byte_data = bytearray()
        if int_datas_num != 0:
            for i in range(0,int_datas_num,8):
                byte_value = 0
                for j in range(8):
                    if i+j < int_datas_num:
                        byte_value <<= 1
                        byte_value |= (int_datas[i+j] & 0xFF) 
                if byte_value == 0 and zero_wait == 0:
                    zero_wait = 1
                elif byte_value == 0 and zero_wait == 1:
                    # byte_data.append(0x00)
                    zero_wait = 0
                elif byte_value != 0 and zero_wait == 0:
                    byte_data.append(byte_value)
                elif byte_value != 0 and zero_wait == 1:
                    byte_data.extend([0]*byte_value)
                    zero_wait = 0
        return byte_data, zero_wait

    def compute_output_crc32(self):
        if not self.file_name or not os.path.isfile(self.file_name):
            return None
        crc32 = 0
        with open(self.file_name, "rb") as file:
            for chunk in iter(lambda: file.read(1024 * 1024), b""):
                crc32 = zlib.crc32(chunk, crc32)
        return crc32 & 0xFFFFFFFF

    def remember_frame_record(self, frame_sn, start_offset, zero_wait_before, written_bytes):
        if frame_sn is None or not written_bytes:
            return
        frame_sn = int(frame_sn)
        self.recent_frame_records[frame_sn] = {
            "start": int(start_offset),
            "zero_wait_before": int(zero_wait_before),
            "bytes": bytes(written_bytes),
            "candidate_counts": {bytes(written_bytes): 1},
        }
        self.recent_frame_order.append(frame_sn)
        while len(self.recent_frame_order) > self.recent_frame_limit:
            old_sn = self.recent_frame_order.pop(0)
            if old_sn not in self.recent_frame_order:
                self.recent_frame_records.pop(old_sn, None)

    def try_correct_duplicate_frame(self, frame_sn, real_data_array):
        if self.file is None or self.file.closed or self.file_info_len == 0:
            return False
        if not self.streaming_mode:
            if self.file.tell() < self.file_info_len:
                return False
            if self.compute_output_crc32() == self.file_info_crc:
                return True
        record = self.recent_frame_records.get(int(frame_sn))
        if not record:
            return False

        if self.streaming_mode:
            int_datas = [int(bit) for bit in real_data_array]
            candidate = bytearray()
            for i in range(0, len(int_datas), 8):
                byte_val = 0
                for j in range(8):
                    if i + j < len(int_datas):
                        byte_val = (byte_val << 1) | (int_datas[i + j] & 1)
                candidate.append(byte_val)
        else:
            candidate, _zero_wait_after = self.decode_real_data_bytes(
                real_data_array,
                record["zero_wait_before"],
            )
        original = record["bytes"]
        candidate = bytes(candidate[:len(original)])
        if len(candidate) != len(original):
            return False
        counts = record.setdefault("candidate_counts", {})
        counts[candidate] = counts.get(candidate, 0) + 1
        candidate_options = [candidate]
        if counts:
            candidate_options.extend(
                payload
                for payload, _count in sorted(counts.items(), key=lambda item: item[1], reverse=True)
                if payload not in candidate_options
            )
            byte_vote = bytearray()
            for idx in range(len(original)):
                byte_counts = {}
                for payload, count in counts.items():
                    byte_counts[payload[idx]] = byte_counts.get(payload[idx], 0) + count
                byte_vote.append(max(byte_counts.items(), key=lambda item: item[1])[0])
            voted_candidate = bytes(byte_vote)
            if voted_candidate not in candidate_options:
                candidate_options.insert(0, voted_candidate)

        current_pos = self.file.tell()
        expected_len = None if self.streaming_mode else self.file_info_len
        try:
            for candidate_option in candidate_options:
                if candidate_option == original:
                    continue
                self.file.seek(record["start"])
                self.file.write(candidate_option)
                if expected_len is not None:
                    self.file.truncate(expected_len)
                self.file.flush()
                if not self.streaming_mode and self.compute_output_crc32() == self.file_info_crc:
                    record["bytes"] = candidate_option
                    record["candidate_counts"] = {candidate_option: counts.get(candidate_option, 1)}
                    self.file.seek(current_pos)
                    return True
                if self.streaming_mode:
                    # In streaming mode use majority: only replace if candidate has more votes
                    cand_count = counts.get(candidate_option, 0)
                    orig_count = counts.get(original, 0)
                    if cand_count > orig_count:
                        record["bytes"] = candidate_option
                        record["candidate_counts"] = {candidate_option: cand_count}
                        self.file.seek(current_pos)
                        return True
                    else:
                        self.file.seek(current_pos)
                        continue

            self.file.seek(record["start"])
            self.file.write(original)
            if expected_len is not None:
                self.file.truncate(expected_len)
            self.file.flush()
            self.file.seek(current_pos)
        except Exception:
            try:
                self.file.seek(current_pos)
            except Exception:
                pass
        return False
    
    def write_real_data_into_file(self, real_data_array, frame_sn=None):
        if self.file is None or self.file.closed:
            return
        start_offset = self.file.tell()
        zero_wait_before = self.zero_wait
        if self.streaming_mode:
            # Streaming data is NOT RLE-encoded — convert bits directly to bytes
            int_datas = [int(bit) for bit in real_data_array]
            byte_data = bytearray()
            for i in range(0, len(int_datas), 8):
                byte_val = 0
                for j in range(8):
                    if i + j < len(int_datas):
                        byte_val = (byte_val << 1) | (int_datas[i + j] & 1)
                byte_data.append(byte_val)
            self.zero_wait = 0
        else:
            byte_data, self.zero_wait = self.decode_real_data_bytes(real_data_array, self.zero_wait)

        if not self.streaming_mode:
            if self.file_info_len != 0:
                remaining = self.file_info_len - self.file.tell()
                if remaining <= 0:
                    return
                byte_data = byte_data[:remaining]
        self.file.write(byte_data)
        if not self.streaming_mode and self.file_info_len != 0 and self.file.tell() >= self.file_info_len:
            self.file.truncate(self.file_info_len)

        # Flush every 500 frames to avoid I/O storm on large files
        self._flush_counter = getattr(self, '_flush_counter', 0) + 1
        if self._flush_counter >= 500:
            self.file.flush()
            self._flush_counter = 0

        self.remember_frame_record(frame_sn, start_offset, zero_wait_before, byte_data)
            
    def cal_error(self):
        total0_num = len(self.datas_0)
        
        # find preamble
        index_0 = self.find_preamble(self.datas_0)
        
        
        if index_0 == -1 and total0_num > 4096:
        	self.datas_0 = []
        	if self.debug == True:
        		print(index_0,total0_num,'\n')
                
        # have at least one frame
        if index_0 != -1:
            if index_0 + self.datas_one_frame_num <= total0_num:                
                header0 = self.repet_dcode(self.datas_0[index_0+self.preamble_bits_num:index_0+self.preamble_bits_num+self.header_bits_num],self.repet)
                header_bits0 = ''.join(str(int(bit)) for bit in header0)
                if len(header_bits0) != self.header_len * 8:
                    self.datas_0 = self.datas_0[index_0 + 1:]
                    return
                try:
                    index0_sn = int(header_bits0, 2)
                except ValueError:
                    self.datas_0 = self.datas_0[index_0 + 1:]
                    return
                if self.debug == True:
                    print('sn:%d, in0:%d, %d, payload_datas = %d (bits)' %(index0_sn, index_0, total0_num, self.payload_data_len*8))

                # EOS detection for streaming mode
                if self.streaming_mode and index0_sn == 0:
                    self._finalize_streaming_file()
                    self.datas_0 = self.datas_0[index_0+self.datas_one_frame_num:]
                    return

                # 缓存文件信息 sn == 1 的包的前 8 字节
                if index0_sn == 1 and self.file_info_len == 0:
                    payload_start = index_0+self.preamble_bits_num+self.header_bits_num
                    payload_bits = self.datas_0[payload_start:index_0+self.datas_one_frame_num]
                    self.file_info_bits = np.append(self.file_info_bits,payload_bits[:8*8])
                    self.file_info_payload_bits = np.append(self.file_info_payload_bits,payload_bits)
                    self.try_decode_file_info()
                if self.file_info_len == 0 and index0_sn > 1:
                    self.try_decode_file_info()
                    
                
                wrote_frame = False
                if self.file_info_len != 0 and index0_sn >= 2 and index0_sn > self.file_start:
                    # 有些情况下会断层丢几包，此时直接补 0（这样接收文件至少看起来还正常一点）
                    # Skip zero-fill in streaming mode — video decoder handles gaps better
                    if not self.streaming_mode and index0_sn > self.file_start + 1:
                        lose = index0_sn - max(self.file_start, 1) - 1
                        if lose > 0:
                            self.missing_frame_count += lose
                            self.max_consecutive_missing_frames = max(self.max_consecutive_missing_frames, lose)
                            for x in range(lose):
                                self.total_file_frame_num += 1
                                self.write_real_data_into_file([0]*self.payload_data_len)
                                
                    self.total_file_frame_num += 1
                    self.decoded_frame_count += 1
                    self.write_real_data_into_file(
                        self.repet_dcode(self.datas_0[index_0+self.preamble_bits_num+self.header_bits_num:index_0+self.datas_one_frame_num],self.repet),
                        frame_sn=index0_sn,
                    )
                    wrote_frame = True
                    # print("total_file_frame_num:%d, file_data_len:%d, file_data_crc:0x%x" %(self.total_file_frame_num,self.file_info_len,self.file_info_crc))
                elif self.file_info_len != 0 and index0_sn >= 2 and index0_sn <= self.file_start:
                    self.duplicate_frame_count += 1
                    self.try_correct_duplicate_frame(
                        index0_sn,
                        self.repet_dcode(self.datas_0[index_0+self.preamble_bits_num+self.header_bits_num:index_0+self.datas_one_frame_num],self.repet),
                    )
                if wrote_frame or index0_sn == 1:
                    self.file_start = max(self.file_start, index0_sn)

                
                # cut the one frame
                self.datas_0 = self.datas_0[index_0+self.datas_one_frame_num:]
              
                self.cal_error()
            
    def work(self, input_items, output_items):
        """example: multiply with constant"""
        o_len = len(output_items[0])
        
        # buffer the input datas
        self.datas_0 = np.append(self.datas_0,input_items[0])
        
        self.cal_error()
        
        if self.file_info_len != 0:
            progress = min(100, int(((self.total_file_frame_num*self.payload_data_len)*100)/self.file_info_len))
            output_items[0][:] = [progress*1.0]*o_len
            #print(o_len,self.total_file_frame_num,self.total_file_frame_num*self.payload_data_len,self.file_info_len,self.file_start)
        else:
            output_items[0][:] = [0.0]*o_len
        
            
        return len(output_items[0])

    def get_link_stats(self):
        total = self.decoded_frame_count + self.missing_frame_count + self.duplicate_frame_count
        per_proxy = None
        if total > 0:
            per_proxy = float(self.missing_frame_count + self.duplicate_frame_count) / float(total)
        return {
            "decoded_frame_count": int(self.decoded_frame_count),
            "missing_frame_count": int(self.missing_frame_count),
            "duplicate_frame_count": int(self.duplicate_frame_count),
            "max_consecutive_missing_frames": int(self.max_consecutive_missing_frames),
            "per_proxy": per_proxy,
        }
