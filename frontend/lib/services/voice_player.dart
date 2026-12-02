import 'dart:async';
import 'dart:typed_data';

import 'package:audioplayers/audioplayers.dart';

/// Audio output abstraction for screen narration so widget tests can run without platform channels.
abstract class VoiceAudioPlayer {
  Stream<bool> get playingStream;
  Future<void> playWav(Uint8List bytes);
  Future<void> stop();
  void dispose();
}

class AudioplayersVoicePlayer implements VoiceAudioPlayer {
  AudioplayersVoicePlayer() {
    _sub = _player.onPlayerStateChanged.listen((state) {
      if (!_controller.isClosed) {
        _controller.add(state == PlayerState.playing);
      }
    });
  }

  final AudioPlayer _player = AudioPlayer();
  final StreamController<bool> _controller = StreamController<bool>.broadcast();
  late final StreamSubscription<PlayerState> _sub;

  @override
  Stream<bool> get playingStream => _controller.stream;

  @override
  Future<void> playWav(Uint8List bytes) async {
    await _player.stop();
    await _player.play(BytesSource(bytes, mimeType: 'audio/wav'));
  }

  @override
  Future<void> stop() => _player.stop();

  @override
  void dispose() {
    _sub.cancel();
    _player.dispose();
    _controller.close();
  }
}
