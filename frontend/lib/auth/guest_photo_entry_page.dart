import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'package:uuid/uuid.dart';

import '../menu/ingredient_photo_page.dart';
import 'guest_auth_api.dart';

class GuestPhotoEntryPage extends StatefulWidget {
  const GuestPhotoEntryPage({super.key, this.authApi});

  final GuestAuthApi? authApi;

  @override
  State<GuestPhotoEntryPage> createState() => _GuestPhotoEntryPageState();
}

class _GuestPhotoEntryPageState extends State<GuestPhotoEntryPage> {
  final _client = http.Client();
  late final _auth = widget.authApi ?? GuestAuthApi(client: _client);

  String? _token;
  String? _consentKey;
  String? _error;
  bool _busy = false;
  bool _needsConsent = false;

  Future<void> _continue() async {
    if (_busy) return;

    setState(() {
      _busy = true;
      _error = null;
    });

    try {
      if (_needsConsent) {
        await _auth.acceptPhotoConsent(
          token: _token!,
          requestKey: _consentKey ??= const Uuid().v4(),
        );
      } else {
        final token = _token ??= await _auth.issueToken();
        if (!mounted) return;

        final me = await _auth.getMe(token);
        if (!mounted) return;

        if (!me.privacyAccepted) {
          setState(() => _needsConsent = true);
          return;
        }
      }

      if (!mounted) return;
      final token = _token!;

      Navigator.of(context).pushReplacement(
        MaterialPageRoute<void>(
          builder: (_) => IngredientPhotoPage(token: token),
        ),
      );
    } on GuestAuthException catch (error) {
      if (mounted) setState(() => _error = error.message);
    } catch (_) {
      if (mounted) {
        setState(() => _error = '서버 연결을 확인하고 다시 시도해줘.');
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  void dispose() {
    _client.close();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: Text(_needsConsent ? '사진 처리 동의' : '체험 시작')),
      body: ListView(
        padding: const EdgeInsets.all(24),
        children: [
          if (_needsConsent)
            const Text('재료 사진 분석과 메뉴 추천을 위해 업로드한 사진을 처리하는 데 동의합니다.'),
          if (_error != null) Text(_error!),
          const SizedBox(height: 16),
          FilledButton(
            onPressed: _busy ? null : _continue,
            child: Text(
              _busy ? '확인 중…' : (_needsConsent ? '동의하고 계속' : '체험 시작'),
            ),
          ),
        ],
      ),
    );
  }
}
