import 'dart:convert';
import 'dart:math';

import 'package:cryptography/cryptography.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

/// Encrypts pending visitor QR evidence at rest in SQLite using AES-256-GCM.
///
/// The symmetric key is generated once with a CSPRNG and stored exclusively in
/// OS-backed secure storage (`FlutterSecureStorage`), never in SQLite or logs.
class QrEvidenceCipher {
  QrEvidenceCipher({
    FlutterSecureStorage storage = const FlutterSecureStorage(),
    this.keyStorageSlot = 'security.qr_evidence_key.v1',
  }) : _storage = storage;

  final FlutterSecureStorage _storage;
  final String keyStorageSlot;
  final AesGcm _algorithm = AesGcm.with256bits();
  final Random _random = Random.secure();

  static final _keyLoads = <String, Future<SecretKey>>{};

  Future<SecretKey> _loadOrCreateKey() async {
    final pending = _keyLoads[keyStorageSlot];
    if (pending != null) return pending;
    final load = _readOrCreateKey();
    _keyLoads[keyStorageSlot] = load;
    try {
      return await load;
    } finally {
      _keyLoads.remove(keyStorageSlot);
    }
  }

  Future<SecretKey> _readOrCreateKey() async {
    final existing = await _storage.read(key: keyStorageSlot);
    if (existing != null && existing.isNotEmpty) {
      final bytes = base64Decode(existing);
      if (bytes.length != 32) {
        throw const FormatException(
          'Invalid QR evidence encryption key length.',
        );
      }
      return SecretKey(bytes);
    }
    final generated = List<int>.generate(32, (_) => _random.nextInt(256));
    await _storage.write(key: keyStorageSlot, value: base64Encode(generated));
    return SecretKey(generated);
  }

  /// Encrypts [plaintext] into `v1:<nonceB64>:<ciphertextB64>:<macB64>`.
  ///
  /// [associatedData] binds the ciphertext to its event/scope metadata so an
  /// encrypted proof cannot be swapped across events or tenants.
  Future<String> encrypt(
    String plaintext, {
    required String associatedData,
  }) async {
    final key = await _loadOrCreateKey();
    final nonce = List<int>.generate(12, (_) => _random.nextInt(256));
    final secretBox = await _algorithm.encrypt(
      utf8.encode(plaintext),
      secretKey: key,
      nonce: nonce,
      aad: utf8.encode(associatedData),
    );
    return 'v1:'
        '${base64Encode(secretBox.nonce)}:'
        '${base64Encode(secretBox.cipherText)}:'
        '${base64Encode(secretBox.mac.bytes)}';
  }

  /// Decrypts an envelope produced by [encrypt] and verifies integrity + AAD.
  Future<String> decrypt(
    String envelope, {
    required String associatedData,
  }) async {
    final parts = envelope.split(':');
    if (parts.length != 4 || parts[0] != 'v1') {
      throw const FormatException('Unsupported encrypted QR proof format.');
    }
    final key = await _loadOrCreateKey();
    final secretBox = SecretBox(
      base64Decode(parts[2]),
      nonce: base64Decode(parts[1]),
      mac: Mac(base64Decode(parts[3])),
    );
    final clearBytes = await _algorithm.decrypt(
      secretBox,
      secretKey: key,
      aad: utf8.encode(associatedData),
    );
    return utf8.decode(clearBytes);
  }
}
