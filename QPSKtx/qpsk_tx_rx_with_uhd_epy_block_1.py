#!/usr/bin/env python
# coding=utf-8
"""
Streaming sender embedded Python block.

The original version encoded the whole selected file into a Python list before
transmission. That works for tiny videos, but a 50 MB video can expand to
hundreds of MB of framed data and make the UI look stuck. This version keeps
the existing on-air frame format, but produces frames on demand in work().
"""

from collections import deque
import os
import queue
import zlib

import numpy as np
from gnuradio import gr
import pmt

STREAMING_SENTINEL = 0xFFFFFFFF
FILENAME_METADATA_MAGIC = b"QFN1"


class epb_blk(gr.sync_block):
    def __init__(
        self,
        file_path=None,
        payload_data_len=36,
        preamble=[0xac, 0xdd, 0xa4, 0xe2, 0xf2, 0x8c, 0x20, 0xfc],
        n_zero_frame=3,
        repet=3,
        n_training_frames=8000,
        n_tail_replays=1,
    ):
        gr.sync_block.__init__(
            self,
            name="MyFileSink",
            in_sig=None,
            out_sig=[np.uint8],
        )

        self.in_port_name = "test/transfer"
        self.message_port_register_in(pmt.intern(self.in_port_name))
        self.set_msg_handler(pmt.intern(self.in_port_name), self.handle_msg)

        self.preamble = bytes(preamble)
        self.payload_data_len = payload_data_len
        self.n_zero_frame = n_zero_frame
        self.repet = repet
        self.n_training_frames = n_training_frames
        self.n_tail_replays = max(1, int(n_tail_replays))

        self.test_data = bytearray()
        self.test_data_len = 0
        self.test_current_position = 0
        self.test = 1

        self.file_path = None
        self.file_size = 0
        self.file_crc32 = 0
        self.file_ready = False
        self.file_data_len = 0
        self.current_position = 0
        self.file_training_remaining = self.test_data_len * self.n_training_frames
        self.transfer_completed = False

        self.source_file = None
        self.encoded_buffer = bytearray()
        self.file_output_buffer = bytearray()
        self.tail_frames = deque(maxlen=1000)
        self.tail_replay = bytearray()
        self.tail_replay_position = 0
        self.tail_replay_cycles_done = 0
        self.header_frames_remaining = 0
        self.frame_num = 2
        self.zero_num = 0
        self.encoded_eof = False
        self.data_frames_done = False
        self.tail_replay_ready = False

        # Streaming mode attributes
        self.streaming_mode = False
        self.streaming_queue = None
        self.streaming_buffer = bytearray()
        self.streaming_eos_requested = False
        self.streaming_header_remaining = 0
        self.streaming_frame_num = 2
        self.streaming_eos_sent = False
        self.streaming_training_remaining = 0

        self._rebuild_test_data()

        if file_path is not None:
            self.load_file(file_path)

    def _rebuild_test_data(self):
        self.test_data = bytearray()
        self.test_data.extend(self.preamble)
        self.test_data.extend([0, 0, 0, 0] * self.repet)
        self.test_data.extend(
            [(x & 0xFF) for x in range(self.payload_data_len)] * self.repet
        )
        self.test_data_len = len(self.test_data)

    def configure(
        self,
        payload_data_len=None,
        repet=None,
        n_zero_frame=None,
        n_training_frames=None,
        n_tail_replays=None,
    ):
        if payload_data_len is not None:
            self.payload_data_len = int(payload_data_len)
        if repet is not None:
            self.repet = int(repet)
        if n_zero_frame is not None:
            self.n_zero_frame = int(n_zero_frame)
        if n_training_frames is not None:
            self.n_training_frames = int(n_training_frames)
        if n_tail_replays is not None:
            self.n_tail_replays = max(1, int(n_tail_replays))

        self._rebuild_test_data()
        self.test_current_position = 0
        self.file_training_remaining = self.test_data_len * self.n_training_frames
        if self.source_file is not None:
            self._reset_file_stream()
        else:
            self.encoded_buffer = bytearray()
            self.file_output_buffer = bytearray()
            self.tail_frames = deque(maxlen=1000)
            self.tail_replay = bytearray()
            self.tail_replay_position = 0
            self.tail_replay_cycles_done = 0
            self.header_frames_remaining = self.n_zero_frame
            self.frame_num = 2
            self.zero_num = 0
            self.encoded_eof = False
            self.data_frames_done = False
            self.tail_replay_ready = False

    def _be32(self, value):
        return bytes(
            [
                (value >> 24) & 0xFF,
                (value >> 16) & 0xFF,
                (value >> 8) & 0xFF,
                value & 0xFF,
            ]
        )

    def _close_source_file(self):
        try:
            if self.source_file is not None:
                self.source_file.close()
        except Exception:
            pass
        self.source_file = None

    def _clear_file_state(self):
        self._close_source_file()
        self.file_path = None
        self.file_size = 0
        self.file_crc32 = 0
        self.file_ready = False
        self.file_data_len = 0
        self.current_position = 0
        self.transfer_completed = False
        self.encoded_buffer = bytearray()
        self.file_output_buffer = bytearray()
        self.tail_frames.clear()
        self.tail_replay = bytearray()

    def _reset_file_stream(self):
        self._close_source_file()
        self.source_file = open(self.file_path, "rb")
        self.encoded_buffer = bytearray()
        self.file_output_buffer = bytearray()
        self.tail_frames = deque(maxlen=1000)
        self.tail_replay = bytearray()
        self.tail_replay_position = 0
        self.tail_replay_cycles_done = 0
        self.header_frames_remaining = self.n_zero_frame
        self.frame_num = 2
        self.zero_num = 0
        self.encoded_eof = False
        self.data_frames_done = False
        self.tail_replay_ready = False
        self.current_position = 0
        self.test_current_position = 0
        self.file_training_remaining = self.test_data_len * self.n_training_frames
        self.transfer_completed = False

    # ---- streaming mode ----

    def _clear_streaming_state(self):
        self.streaming_mode = False
        self.streaming_queue = None
        self.streaming_buffer = bytearray()
        self.streaming_eos_requested = False
        self.streaming_header_remaining = 0
        self.streaming_frame_num = 2
        self.streaming_eos_sent = False
        self.streaming_training_remaining = 0

    def start_streaming(self, data_queue):
        self._clear_file_state()
        self._clear_streaming_state()
        self.streaming_mode = True
        self.streaming_queue = data_queue
        self.file_ready = True
        self.file_size = STREAMING_SENTINEL
        self.file_crc32 = 0
        self.file_data_len = 0
        self.transfer_completed = False
        self.test = 0
        self.test_current_position = 0
        self.streaming_training_remaining = self.test_data_len * self.n_training_frames
        self.streaming_header_remaining = self.n_zero_frame
        self.streaming_frame_num = 2
        self.streaming_eos_requested = False
        self.streaming_eos_sent = False
        self.streaming_buffer = bytearray()

    def stop_streaming(self):
        self.streaming_eos_requested = True

    def _make_streaming_header_frame(self):
        file_info = self._be32(STREAMING_SENTINEL) + self._be32(0)
        payload = file_info + bytes([0x55]) * (self.payload_data_len * self.repet - len(file_info))
        return self.preamble + self._be32(1) * self.repet + payload

    def _make_eos_frame(self):
        payload = bytes([0xFF]) * self.payload_data_len * self.repet
        return self.preamble + self._be32(0) * self.repet + payload

    def _next_streaming_payload(self):
        while len(self.streaming_buffer) < self.payload_data_len:
            if self.streaming_queue is None:
                return None
            try:
                chunk = self.streaming_queue.get_nowait()
                if chunk is None:
                    self.streaming_eos_requested = True
                    break
                self.streaming_buffer.extend(chunk)
            except queue.Empty:
                break

        if len(self.streaming_buffer) >= self.payload_data_len:
            payload = bytes(self.streaming_buffer[:self.payload_data_len])
            del self.streaming_buffer[:self.payload_data_len]
            return payload

        if self.streaming_eos_requested and len(self.streaming_buffer) > 0:
            payload = bytes(self.streaming_buffer)
            self.streaming_buffer.clear()
            payload += bytes([0x00]) * (self.payload_data_len - len(payload))
            return payload

        if self.streaming_eos_requested:
            return None

        return None

    def _ensure_streaming_output(self, needed):
        while len(self.file_output_buffer) < needed and not self.transfer_completed:
            if self.streaming_header_remaining > 0:
                frame = self._make_streaming_header_frame()
                self.file_output_buffer.extend(frame)
                self.streaming_header_remaining -= 1
                self.file_data_len += len(frame)
                continue

            if not self.streaming_eos_sent:
                payload = self._next_streaming_payload()
                if payload is not None:
                    frame = self._make_data_frame(self.streaming_frame_num, payload)
                    self.file_output_buffer.extend(frame)
                    self.file_data_len += len(frame)
                    if self.streaming_frame_num < 10:
                        self.file_output_buffer.extend(frame)
                        self.file_output_buffer.extend(frame)
                    self.streaming_frame_num += 1
                    continue
                if self.streaming_eos_requested:
                    self.streaming_eos_remaining = 64
                    self.streaming_eos_sent = True
                else:
                    break

            if self.streaming_eos_sent and getattr(self, "streaming_eos_remaining", 0) > 0:
                eos_frame = self._make_eos_frame()
                self.file_output_buffer.extend(eos_frame)
                self.streaming_eos_remaining -= 1
                if self.streaming_eos_remaining <= 0:
                    self.transfer_completed = True
                    self.test = 1
                continue

    # ---- end streaming mode ----

    def load_file(self, file_path):
        if not file_path or not os.path.isfile(file_path):
            self._clear_file_state()
            return False

        file_size = 0
        crc32 = 0
        with open(file_path, "rb") as file:
            for chunk in iter(lambda: file.read(1024 * 1024), b""):
                file_size += len(chunk)
                crc32 = zlib.crc32(chunk, crc32)

        if file_size <= 0 or file_size >= 0xFFFFFFFF:
            self._clear_file_state()
            return False

        self.file_path = file_path
        self.file_size = file_size
        self.file_crc32 = crc32 & 0xFFFFFFFF
        self.file_ready = True
        self.file_data_len = 0
        self._reset_file_stream()
        print(
            "stream file ready:%d bytes, crc32:0x%08x, pre_file_frame_num:%d"
            % (self.file_size, self.file_crc32, self.n_zero_frame)
        )
        return True

    def _make_header_frame(self):
        file_info = self._be32(self.file_size) + self._be32(self.file_crc32)
        capacity = self.payload_data_len * self.repet
        payload = bytearray(file_info)
        max_name_len = min(255, capacity - len(file_info) - len(FILENAME_METADATA_MAGIC) - 1)
        if max_name_len > 0:
            name = os.path.basename(self.file_path or "")
            name_bytes = name.encode("utf-8", "ignore")
            if len(name_bytes) > max_name_len:
                name_bytes = name_bytes[:max_name_len]
                name_bytes = name_bytes.decode("utf-8", "ignore").encode("utf-8")
            if name_bytes:
                payload.extend(FILENAME_METADATA_MAGIC)
                payload.append(len(name_bytes))
                payload.extend(name_bytes)
        payload = bytes(payload) + bytes([0x55]) * (capacity - len(payload))
        return self.preamble + self._be32(1) * self.repet + payload

    def _make_data_frame(self, frame_num, payload):
        return self.preamble + self._be32(frame_num) * self.repet + bytes(payload) * self.repet

    def _append_tx_frame(self, frame):
        self.file_output_buffer.extend(frame)
        self.tail_frames.append(frame)
        self.file_data_len += len(frame)

    def _fill_encoded_buffer(self, target_len):
        while len(self.encoded_buffer) < target_len and not self.encoded_eof:
            chunk = self.source_file.read(64 * 1024)
            if not chunk:
                if self.zero_num > 0:
                    self.encoded_buffer.extend([0, self.zero_num])
                    self.zero_num = 0
                self.encoded_eof = True
                self._close_source_file()
                break

            for data in chunk:
                if data == 0:
                    self.zero_num += 1
                    if self.zero_num > 0xFF:
                        self.encoded_buffer.extend([0x00, 0xFF])
                        self.zero_num -= 0xFF
                else:
                    if self.zero_num == 0:
                        self.encoded_buffer.append(data)
                    else:
                        self.encoded_buffer.extend([0, self.zero_num, data])
                        self.zero_num = 0

    def _next_payload(self):
        self._fill_encoded_buffer(self.payload_data_len)

        if len(self.encoded_buffer) >= self.payload_data_len:
            payload = self.encoded_buffer[: self.payload_data_len]
            del self.encoded_buffer[: self.payload_data_len]
            return payload

        if self.encoded_eof and len(self.encoded_buffer) > 0:
            payload = bytearray(self.encoded_buffer)
            self.encoded_buffer.clear()
            payload.extend([0] * (self.payload_data_len - len(payload)))
            self.data_frames_done = True
            return payload

        if self.encoded_eof:
            self.data_frames_done = True

        return None

    def _prepare_tail_replay(self):
        if self.tail_replay_ready:
            return
        self.tail_replay = bytearray()
        for frame in self.tail_frames:
            self.tail_replay.extend(frame)
        self.tail_replay_position = 0
        self.tail_replay_cycles_done = 0
        self.tail_replay_ready = True

    def _ensure_file_output(self, needed):
        while len(self.file_output_buffer) < needed and not self.transfer_completed:
            if self.header_frames_remaining > 0:
                self._append_tx_frame(self._make_header_frame())
                self.header_frames_remaining -= 1
                continue

            if not self.data_frames_done:
                payload = self._next_payload()
                if payload is None:
                    continue
                frame = self._make_data_frame(self.frame_num, payload)
                self._append_tx_frame(frame)
                if self.frame_num < 10:
                    self._append_tx_frame(frame)
                self.frame_num += 1
                continue

            self._prepare_tail_replay()
            tail_left = len(self.tail_replay) - self.tail_replay_position
            if tail_left > 0:
                take = min(needed - len(self.file_output_buffer), tail_left)
                self.file_output_buffer.extend(
                    self.tail_replay[
                        self.tail_replay_position : self.tail_replay_position + take
                    ]
                )
                self.tail_replay_position += take
            else:
                if self.tail_replay_cycles_done + 1 < self.n_tail_replays:
                    self.tail_replay_cycles_done += 1
                    self.tail_replay_position = 0
                else:
                    self.transfer_completed = True

    def handle_msg(self, msg):
        x = pmt.to_python(msg)[1]
        if x == 1:
            if self.streaming_mode:
                return
            if not self.file_ready:
                self.test = 1
                return
            self._reset_file_stream()
            self.test = 0
        else:
            if self.streaming_mode:
                self.test_current_position = 0
                self.test = 1
                return
            self.test_current_position = 0
            self.transfer_completed = False
            self._close_source_file()
            self.test = 1

    def write_test_data(self, out, start, count):
        written = 0
        while written < count:
            n = min(count - written, self.test_data_len - self.test_current_position)
            out[start + written : start + written + n] = self.test_data[
                self.test_current_position : self.test_current_position + n
            ]
            written += n
            self.test_current_position += n
            self.test_current_position %= self.test_data_len

    def work(self, input_items, output_items):
        o_len = len(output_items[0])

        if self.test == 1:
            self.write_test_data(output_items[0], 0, o_len)
            return o_len

        if self.streaming_mode:
            return self._work_streaming(output_items, o_len)

        if not self.file_ready:
            self.write_test_data(output_items[0], 0, o_len)
            self.test = 1
            return o_len

        idx = 0
        while idx < o_len:
            if self.file_training_remaining > 0:
                n = min(o_len - idx, self.file_training_remaining)
                self.write_test_data(output_items[0], idx, n)
                self.file_training_remaining -= n
                idx += n
                continue

            needed = o_len - idx
            self._ensure_file_output(needed)
            available = min(needed, len(self.file_output_buffer))
            if available > 0:
                output_items[0][idx : idx + available] = self.file_output_buffer[:available]
                del self.file_output_buffer[:available]
                idx += available
                continue

            output_items[0][idx:o_len] = [0] * (o_len - idx)
            if self.transfer_completed:
                self.test = 1
            break

        return o_len

    def _work_streaming(self, output_items, o_len):
        idx = 0
        while idx < o_len:
            # Training phase: write directly to output (fast path like original file xfer)
            if self.streaming_training_remaining > 0:
                n = min(o_len - idx, self.streaming_training_remaining)
                self.write_test_data(output_items[0], idx, n)
                self.streaming_training_remaining -= n
                idx += n
                continue

            needed = o_len - idx
            self._ensure_streaming_output(needed)
            available = min(needed, len(self.file_output_buffer))
            if available > 0:
                output_items[0][idx : idx + available] = self.file_output_buffer[:available]
                del self.file_output_buffer[:available]
                idx += available
                continue

            output_items[0][idx:o_len] = [0] * (o_len - idx)
            break

        return o_len
