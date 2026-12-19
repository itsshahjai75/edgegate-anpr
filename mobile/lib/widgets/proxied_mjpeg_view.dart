import 'dart:async';
import 'dart:typed_data';
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

class ProxiedMjpegView extends StatefulWidget {
  final String streamUrl;
  final String snapshotUrl;

  const ProxiedMjpegView({
    super.key,
    required this.streamUrl,
    required this.snapshotUrl,
  });

  @override
  State<ProxiedMjpegView> createState() => _ProxiedMjpegViewState();
}

class _ProxiedMjpegViewState extends State<ProxiedMjpegView> {
  http.Client? _client;
  StreamSubscription<List<int>>? _sub;
  Uint8List? _frameBytes;
  bool _hasError = false;
  final List<int> _buffer = [];

  @override
  void initState() {
    super.initState();
    _startStream();
  }

  @override
  void didUpdateWidget(covariant ProxiedMjpegView oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.streamUrl != widget.streamUrl) {
      _stopStream();
      _startStream();
    }
  }

  @override
  void dispose() {
    _stopStream();
    super.dispose();
  }

  void _stopStream() {
    _sub?.cancel();
    _sub = null;
    _client?.close();
    _client = null;
    _buffer.clear();
  }

  Future<void> _startStream() async {
    _hasError = false;
    final client = http.Client();
    _client = client;
    try {
      final req = http.Request('GET', Uri.parse(widget.streamUrl));
      final res = await client.send(req);
      if (res.statusCode != 200) {
        if (mounted) setState(() => _hasError = true);
        return;
      }

      _sub = res.stream.listen(
        (chunk) {
          _buffer.addAll(chunk);
          _extractFrames();
        },
        onError: (_) {
          if (mounted) setState(() => _hasError = true);
        },
        onDone: () {
          if (mounted) setState(() => _hasError = true);
        },
        cancelOnError: true,
      );
    } catch (_) {
      if (mounted) setState(() => _hasError = true);
    }
  }

  void _extractFrames() {
    while (true) {
      int start = -1;
      for (int i = 0; i < _buffer.length - 1; i++) {
        if (_buffer[i] == 0xFF && _buffer[i + 1] == 0xD8) {
          start = i;
          break;
        }
      }
      if (start < 0) {
        if (_buffer.length > 65536) _buffer.clear();
        return;
      }
      int end = -1;
      for (int i = start + 2; i < _buffer.length - 1; i++) {
        if (_buffer[i] == 0xFF && _buffer[i + 1] == 0xD9) {
          end = i + 2;
          break;
        }
      }
      if (end < 0) {
        if (start > 0) _buffer.removeRange(0, start);
        return;
      }
      final frame = Uint8List.fromList(_buffer.sublist(start, end));
      _buffer.removeRange(0, end);
      if (mounted) {
        setState(() {
          _frameBytes = frame;
          _hasError = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    if (_frameBytes != null) {
      return Image.memory(
        _frameBytes!,
        gaplessPlayback: true,
        fit: BoxFit.contain,
        width: double.infinity,
      );
    }
    if (_hasError) {
      return Image.network(
        widget.snapshotUrl,
        fit: BoxFit.contain,
        errorBuilder: (_, __, ___) => const Center(
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Icon(Icons.videocam_off, color: Colors.white54, size: 32),
              SizedBox(height: 6),
              Text('Stream Connecting...', style: TextStyle(color: Colors.white54, fontSize: 12)),
            ],
          ),
        ),
      );
    }
    return const Center(child: CircularProgressIndicator(strokeWidth: 2));
  }
}
