import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_compliance/flutter_compliance.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  testWidgets('jurisdiction, required field labels and verification state come from the server', (tester) async {
    final api = Dio();
    api.interceptors.add(InterceptorsWrapper(onRequest: (options, handler) {
      handler.resolve(Response(requestOptions: options, statusCode: 200, data: {
        'applicable': true, 'city_name': 'Hyderabad', 'state_code': 'TS', 'authority_code': 'TS_GHMC',
        'status': 'draft', 'version': 2, 'review_reason': null,
        'privacy_version': 'privacy-v1', 'terms_version': 'terms-v1', 'values': {'full_name': 'Test Partner'},
        'documents': [{'id': 'd1', 'field_key': 'motor_insurance', 'filename': 'insurance.pdf', 'status': 'pending', 'review_reason': null, 'expires_on': '2027-01-01', 'perpetual': false}],
        'issues': [{'field': 'motor_insurance', 'reason': 'Document verification is pending or rejected'}],
        'fields': [
          {'key': 'full_name', 'label': 'Full legal name', 'kind': 'text', 'group': 'Identity', 'required': true, 'applicable': true, 'basis': 'legal', 'requirement_scope': 'national'},
          {'key': 'motor_insurance', 'label': 'Motor insurance', 'kind': 'document', 'group': 'Vehicle', 'required': true, 'applicable': true, 'basis': 'legal', 'requirement_scope': 'national'},
        ],
      }));
    }));
    await tester.pumpWidget(MaterialApp(home: ComplianceScreen(api: api, subjectPath: 'partner/me')));
    await tester.pumpAndSettle();
    expect(find.text('Hyderabad · TS'), findsOneWidget);
    expect(find.textContaining('TS_GHMC'), findsOneWidget);
    await tester.tap(find.text('Identity'));
    await tester.pumpAndSettle();
    expect(find.text('Full legal name *'), findsOneWidget);
    expect(find.text('Test Partner'), findsOneWidget);
    await tester.tap(find.text('Vehicle'));
    await tester.pumpAndSettle();
    expect(find.text('Motor insurance *'), findsOneWidget);
    expect(find.textContaining('insurance.pdf · pending'), findsOneWidget);
  });

  testWidgets('unsupported subjects have no editable compliance form', (tester) async {
    final api = Dio();
    api.interceptors.add(InterceptorsWrapper(onRequest: (options, handler) => handler.resolve(Response(requestOptions: options, statusCode: 200, data: {'applicable': false}))));
    await tester.pumpWidget(MaterialApp(home: ComplianceScreen(api: api, subjectPath: 'restaurant/test')));
    await tester.pumpAndSettle();
    expect(find.text('Save draft'), findsNothing);
    expect(find.textContaining('Indian delivery partners'), findsOneWidget);
  });
}
