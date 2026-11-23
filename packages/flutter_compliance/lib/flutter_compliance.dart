import 'dart:convert';
import 'package:dio/dio.dart';
import 'package:file_picker_platform_interface/file_picker_platform_interface.dart';
import 'package:flutter/material.dart';

class ComplianceScreen extends StatefulWidget {
  const ComplianceScreen({super.key, required this.api, required this.subjectPath});
  final Dio api;
  final String subjectPath;
  @override State<ComplianceScreen> createState() => _ComplianceScreenState();
}

class _ComplianceScreenState extends State<ComplianceScreen> {
  Map<String, dynamic>? profile;
  final inputs = <String, TextEditingController>{};
  bool busy = false, accepted = false;
  String? error;
  List<Map<String, dynamic>> get fields => (profile?['fields'] as List? ?? []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
  List<Map<String, dynamic>> get documents => (profile?['documents'] as List? ?? []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
  String get base => '/api/v1/compliance/${widget.subjectPath}';
  @override void initState() { super.initState(); _load(); }
  @override void dispose() { for (final c in inputs.values) { c.dispose(); } super.dispose(); }
  String message(Object e) {
    if (e is DioException) {
      final data = e.response?.data;
      if (data is Map && data['error'] is Map) return '${data['error']['message']}';
      if (e.response?.statusCode == 422) return 'Check document dates, file format and field values.';
    }
    return 'Unable to complete this request. Please retry.';
  }
  Future<void> _load() async {
    try {
      final response = await widget.api.get(base);
      if (!mounted) return;
      setState(() {
        profile = Map<String, dynamic>.from(response.data as Map);
        accepted = profile!['notices_accepted'] == true;
        final values = profile!['values'] as Map? ?? {};
        for (final field in fields.where((f) => f['kind'] != 'document')) {
          final key = field['key'] as String;
          inputs.putIfAbsent(key, () => TextEditingController()).text = '${values[key] ?? ''}';
        }
        error = null;
      });
    } catch (e) { if (mounted) setState(() => error = message(e)); }
  }
  Future<void> _saveData() async {
    final response = await widget.api.post('$base/data', data: {
      'expected_version': profile?['version'] ?? 0,
      'values': {for (final entry in inputs.entries) entry.key: entry.value.text.trim()},
      'accept_notices': accepted,
      'privacy_version': profile?['privacy_version'], 'terms_version': profile?['terms_version'],
    });
    profile!['version'] = response.data['version'];
  }
  Future<void> _save() async {
    if (busy || profile == null) return;
    setState(() { busy = true; error = null; });
    try { await _saveData(); await _load(); }
    catch (e) { if (mounted) setState(() => error = message(e)); }
    finally { if (mounted) setState(() => busy = false); }
  }
  Future<void> _submit() async {
    if (busy || profile == null) return;
    setState(() { busy = true; error = null; });
    try {
      await _saveData();
      await widget.api.post('$base/submit', data: {'expected_version': profile!['version']});
      await _load();
      if (mounted && error == null) ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Submitted for independent verification.')));
    } catch (e) { if (mounted) setState(() => error = message(e)); }
    finally { if (mounted) setState(() => busy = false); }
  }
  Future<void> _withdraw(Map<String, dynamic> doc) async {
    if (busy) return;
    setState(() { busy = true; error = null; });
    try {
      await widget.api.post('/api/v1/compliance/documents/${doc['id']}/withdraw', data: {'expected_version': profile!['version']});
      await _load();
    } catch (e) { if (mounted) setState(() => error = message(e)); }
    finally { if (mounted) setState(() => busy = false); }
  }
  Future<void> _upload(Map<String, dynamic> field) async {
    if (busy) return;
    PlatformFile? file;
    try {
      file = await FilePickerPlatform.instance.pickFile(type: FileType.custom,
        allowedExtensions: field['key'] == 'selfie_video' ? ['mp4'] : ['pdf', 'png', 'jpg', 'jpeg']);
    } catch (_) { if (mounted) setState(() => error = 'File selection is unavailable on this device.'); return; }
    if (file == null || !mounted) return;
    final size = await file.length();
    if (size == null || size > 4 * 1024 * 1024) { setState(() => error = 'Select a file up to 4 MiB.'); return; }
    final bytes = await file.readAsBytes();
    if (!mounted) return;
    var from = '', expiry = '';
    var perpetual = false, masked = false;
    final identity = ['identity_document', 'signatory_identity'].contains(field['key']);
    final confirmed = await showDialog<bool>(context: context, builder: (ctx) => StatefulBuilder(builder: (ctx, update) => AlertDialog(
      title: Text('Upload ${field['label']}'),
      content: SingleChildScrollView(child: Column(mainAxisSize: MainAxisSize.min, children: [
        Text(file!.name), const SizedBox(height: 12),
        TextField(onChanged: (v) => from = v, decoration: const InputDecoration(labelText: 'Valid from (YYYY-MM-DD, optional)')),
        if (!perpetual) TextField(onChanged: (v) => expiry = v, decoration: InputDecoration(labelText: field['validity_required'] == true ? 'Expires on (YYYY-MM-DD, required)' : 'Expires on (YYYY-MM-DD, optional)')),
        if (field['key'] == 'fssai_document') CheckboxListTile(contentPadding: EdgeInsets.zero, value: perpetual, onChanged: (v) => update(() => perpetual = v ?? false), title: const Text('Perpetual FSSAI authorisation')),
        if (identity) CheckboxListTile(contentPadding: EdgeInsets.zero, value: masked, onChanged: (v) => update(() => masked = v ?? false), title: const Text('If this is Aadhaar, its full number is irretrievably masked.')),
        const Text('Evidence is encrypted and visible only to authorised reviewers. Uploading does not mark it verified.'),
      ])),
      actions: [TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
        FilledButton(onPressed: identity && !masked ? null : () => Navigator.pop(ctx, true), child: const Text('Upload'))],
    )));
    if (confirmed != true || !mounted) return;
    setState(() { busy = true; error = null; });
    try {
      await _saveData();
      final extension = (file.extension ?? '').toLowerCase();
      await widget.api.post('$base/documents', data: {
        'expected_version': profile!['version'], 'field_key': field['key'], 'filename': file.name,
        'content_type': {'pdf': 'application/pdf', 'png': 'image/png', 'jpg': 'image/jpeg', 'jpeg': 'image/jpeg', 'mp4': 'video/mp4'}[extension],
        'content_base64': base64Encode(bytes),
        'valid_from': from.trim().isEmpty ? null : from.trim(),
        'expires_on': perpetual || expiry.trim().isEmpty ? null : expiry.trim(),
        'perpetual': perpetual, 'masked_identity_confirmed': masked,
      });
      await _load();
    } catch (e) { if (mounted) setState(() => error = message(e)); }
    finally { if (mounted) setState(() => busy = false); }
  }
  Widget _field(Map<String, dynamic> field) {
    final key = field['key'] as String;
    final label = '${field['label']}${field['required'] == true ? ' *' : ' (optional)'}';
    final basis = field['required'] == true ? '${field['basis'] == 'legal' ? 'Legal compliance' : 'Quickbuddy policy'} · ${field['requirement_scope']}' : 'Optional';
    if (field['kind'] == 'document') {
      final matches = documents.where((d) => d['field_key'] == key);
      final doc = matches.isEmpty ? null : matches.first;
      return Card(child: ListTile(title: Text(label),
        subtitle: Text('$basis\n${doc == null ? 'Not uploaded' : '${doc['filename']} · ${doc['status']}'}${doc?['review_reason'] == null ? '' : '\n${doc!['review_reason']}'}${doc?['perpetual'] == true ? '\nPerpetual validity' : doc?['expires_on'] == null ? '' : '\nValid until ${doc!['expires_on']}'}'),
        trailing: Wrap(children: [
          IconButton(tooltip: 'Upload or replace document', onPressed: busy ? null : () => _upload(field), icon: const Icon(Icons.upload_file)),
          if (doc != null) IconButton(tooltip: 'Withdraw document', onPressed: busy ? null : () => _withdraw(doc), icon: const Icon(Icons.delete_outline)),
        ]),
      ));
    }
    if (field['kind'] == 'select') {
      final value = inputs[key]!.text;
      return Padding(padding: const EdgeInsets.only(bottom: 16), child: DropdownButtonFormField<String>(
        key: ValueKey('$key:$value'), initialValue: value.isEmpty ? null : value, isExpanded: true,
        decoration: InputDecoration(labelText: label, helperText: basis),
        items: (field['options'] as List).map((v) => DropdownMenuItem<String>(value: '$v', child: Text('$v'.replaceAll('_', ' '), overflow: TextOverflow.ellipsis))).toList(),
        onChanged: busy ? null : (v) { inputs[key]!.text = v ?? ''; _save(); },
      ));
    }
    return Padding(padding: const EdgeInsets.only(bottom: 16), child: TextField(controller: inputs[key], enabled: !busy,
      obscureText: key == 'bank_account', maxLength: 2000,
      keyboardType: field['kind'] == 'phone' ? TextInputType.phone : ['money', 'account', 'postcode', 'last_four', 'fssai'].contains(field['kind']) ? TextInputType.number : TextInputType.text,
      decoration: InputDecoration(labelText: label, helperText: field['kind'] == 'date' ? '$basis · YYYY-MM-DD' : basis, counterText: ''),
    ));
  }
  @override Widget build(BuildContext context) => Scaffold(appBar: AppBar(title: const Text('Compliance and documents')),
    body: RefreshIndicator(onRefresh: _load, child: ListView(padding: const EdgeInsets.all(16), physics: const AlwaysScrollableScrollPhysics(), children: [
      if (error != null) Card(child: Padding(padding: const EdgeInsets.all(12), child: Text(error!))),
      if (profile == null && error == null) const Center(child: CircularProgressIndicator()),
      if (profile?['applicable'] == false) const Text('This compliance catalog applies to Indian delivery partners and food restaurants.'),
      if (profile?['applicable'] == true) ...[
        Text('${profile!['city_name']} · Common compliance', style: Theme.of(context).textTheme.titleLarge),
        Text('Common information catalog · ${profile!['status']}'),
        if (profile!['review_reason'] != null) Text('Reviewer: ${profile!['review_reason']}'),
        const SizedBox(height: 12),
        const Text('Required fields are marked *. Save drafts to refresh requirements after changing vehicle, employment, business or tax status. Changes require a new approval and pause availability.'),
        ExpansionTile(title: Text('${(profile!['issues'] as List).length} compliance checks remaining'), children: [
          for (final issue in profile!['issues'] as List) ListTile(dense: true, title: Text('${issue['field']}: ${issue['reason']}')),
        ]),
        for (final group in fields.map((f) => f['group'] as String).toSet()) ExpansionTile(key: ValueKey('compliance-group-$group'), title: Text(group), children: [
          for (final field in fields.where((f) => f['group'] == group && f['applicable'] == true)) Padding(padding: const EdgeInsets.symmetric(horizontal: 8), child: _field(field)),
        ]),
        const SizedBox(height: 16),
        const Text('Privacy notice: identity, payment, vehicle, insurance and business evidence is used for onboarding, statutory registration, payouts and safety. Documents are restricted to authorised staff, retained for applicable legal/business needs, and must not contain an unmasked Aadhaar number. Contact Quickbuddy support for access, correction or retention questions. A selfie video is optional. Government registration must use its prescribed authorised process.'),
        const SizedBox(height: 8),
        Text('Onboarding terms ${profile!['terms_version']}: provide accurate records, keep authorisations current, and follow the signed engagement/merchant agreement. Uploading evidence does not constitute approval. Privacy notice ${profile!['privacy_version']}.'),
        CheckboxListTile(contentPadding: EdgeInsets.zero, value: accepted, onChanged: busy ? null : (v) => setState(() => accepted = v ?? false), title: const Text('I have read the privacy notice and accept the onboarding terms.')),
        const Text('This acceptance does not subscribe you to marketing notifications.'),
        const SizedBox(height: 12),
        OutlinedButton(onPressed: busy ? null : _save, child: const Text('Save draft')),
        FilledButton(onPressed: busy ? null : _submit, child: Text(busy ? 'Please wait…' : 'Submit for verification')),
      ],
      if (error != null) TextButton(onPressed: busy ? null : _load, child: const Text('Retry')),
    ])));
}
