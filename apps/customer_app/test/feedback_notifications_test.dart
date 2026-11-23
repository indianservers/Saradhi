import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_core/flutter_core.dart';
import 'package:flutter_test/flutter_test.dart';
import '../lib/main.dart' as app;

void main() {
  testWidgets(
    'notification categories filter live messages and mark them read',
    (tester) async {
      final dio = Dio();
      var read = false;
      final categories = <String?>[];
      dio.interceptors.add(
        InterceptorsWrapper(
          onRequest: (options, handler) {
            if (options.path.endsWith('/read')) {
              read = true;
              handler.resolve(
                Response(
                  requestOptions: options,
                  data: {'id': 'n1'},
                  statusCode: 200,
                ),
              );
              return;
            }
            categories.add(options.queryParameters['category'] as String?);
            handler.resolve(
              Response(
                requestOptions: options,
                statusCode: 200,
                data: {
                  'items': [
                    {
                      'id': 'n1',
                      'category': 'offers',
                      'title': 'Lunch offer',
                      'body': 'A new lunch offer',
                      'read_at': read ? '2026-10-27T10:00:00Z' : null,
                      'created_at': '2026-10-27T09:00:00Z',
                    },
                  ],
                  'unread_counts': {'offers': read ? 0 : 1},
                  'next_cursor': null,
                },
              ),
            );
          },
        ),
      );
      await tester.pumpWidget(
        ProviderScope(
          overrides: [app.transportProvider.overrideWithValue(dio)],
          child: const MaterialApp(
            home: Scaffold(body: app.NotificationsScreen(initialCategory: 'greetings')),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(categories.last, 'greetings');
    expect(find.text('Lunch offer'), findsOneWidget);
      expect(find.text('Offers (1)'), findsOneWidget);
      await tester.tap(find.text('Offers (1)'));
      await tester.pumpAndSettle();
      expect(categories.last, 'offers');
      await tester.tap(find.text('Lunch offer'));
      await tester.pumpAndSettle();
      expect(read, isTrue);
      expect(find.text('Offers (0)'), findsOneWidget);
      final before = categories.length;
      await tester.pump(const Duration(seconds: 5));
      await tester.pumpAndSettle();
      expect(categories.length, greaterThan(before));
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );

  testWidgets(
    'restaurant reviews show food, comment and verified purchase label',
    (tester) async {
      final dio = Dio();
      dio.interceptors.add(
        InterceptorsWrapper(
          onRequest: (options, handler) {
            handler.resolve(
              Response(
                requestOptions: options,
                statusCode: 200,
                data: {
                  'average_rating': '4.5',
                  'review_count': 2,
                  'next_cursor': null,
                  'items': [
                    {
                      'id': 'r1',
                      'rating': 5,
                      'body': 'Fresh and delicious',
                      'product_name': 'Vegetable biryani',
                      'created_at': '2026-10-27',
                    },
                  ],
                },
              ),
            );
          },
        ),
      );
      await tester.pumpWidget(
        ProviderScope(
          overrides: [app.transportProvider.overrideWithValue(dio)],
          child: const MaterialApp(
            home: app.RestaurantReviewsScreen(branchId: 'b1'),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.textContaining('4.5 / 5'), findsOneWidget);
      expect(find.textContaining('Vegetable biryani'), findsOneWidget);
      expect(find.textContaining('Verified purchase'), findsOneWidget);
      expect(find.textContaining('Fresh and delicious'), findsOneWidget);
    },
  );
}
