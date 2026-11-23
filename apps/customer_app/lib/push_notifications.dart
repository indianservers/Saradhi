import 'dart:async';
import 'dart:math';

import 'package:dio/dio.dart';
import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:flutter_networking/flutter_networking.dart';

@pragma('vm:entry-point')
Future<void> backgroundPush(RemoteMessage message) async {
  await Firebase.initializeApp();
  // Notification payloads are displayed by Android/APNs. Do not display twice here.
}

const pushCategories = <String, String>{
  'offers': 'Offers',
  'greetings': 'Greetings',
  'transactional': 'Transactional',
};

class CustomerPushNotifications with WidgetsBindingObserver {
  CustomerPushNotifications({required this.tokens, required this.onOpen});
  final SecureTokenStore tokens;
  final void Function(String category) onOpen;
  final status = ValueNotifier<String>(
    'Push notifications are not configured.',
  );
  final local = FlutterLocalNotificationsPlugin();
  bool ready = false, stopped = false;
  Future<void>? initializing;
  bool get supported =>
      !kIsWeb &&
      (defaultTargetPlatform == TargetPlatform.android ||
          defaultTargetPlatform == TargetPlatform.iOS);

  Future<void> initialize() => initializing ??= _initialize();
  Future<void> _initialize() async {
    if (!supported) return;
    try {
      await Firebase.initializeApp();
      FirebaseMessaging.onBackgroundMessage(backgroundPush);
      await local.initialize(
        settings: const InitializationSettings(
          android: AndroidInitializationSettings('ic_notification'),
          iOS: DarwinInitializationSettings(
            requestAlertPermission: false,
            requestBadgePermission: false,
            requestSoundPermission: false,
          ),
        ),
        onDidReceiveNotificationResponse: (response) => _open(response.payload),
      );
      final android = local
          .resolvePlatformSpecificImplementation<
            AndroidFlutterLocalNotificationsPlugin
          >();
      for (final entry in pushCategories.entries) {
        await android?.createNotificationChannel(
          AndroidNotificationChannel(
            'quickbuddy_${entry.key}',
            entry.value,
            description: '${entry.value} from Quickbuddy',
            importance: entry.key == 'transactional'
                ? Importance.high
                : Importance.defaultImportance,
          ),
        );
      }
      await FirebaseMessaging.instance
          .setForegroundNotificationPresentationOptions(
            alert: true,
            badge: true,
            sound: true,
          );
      FirebaseMessaging.onMessage.listen((message) {
        unawaited(
          _foreground(message).catchError((Object _) {
            status.value = 'Unable to display notification.';
          }),
        );
      });
      FirebaseMessaging.onMessageOpenedApp.listen(
        (message) => _open(message.data['category']),
      );
      FirebaseMessaging.instance.onRegistered.listen((token) {
        unawaited(
          _syncToken(token).catchError((Object _) {
            status.value =
                'Push registration needs a retry. Tap Enable notifications.';
          }),
        );
      });
      ready = true;
      WidgetsBinding.instance.addObserver(this);
      final initial = await FirebaseMessaging.instance.getInitialMessage();
      final localLaunch = await local.getNotificationAppLaunchDetails();
      if (initial != null) {
        _open(initial.data['category']);
      } else if (localLaunch?.didNotificationLaunchApp == true) {
        _open(localLaunch?.notificationResponse?.payload);
      }
      await sync();
    } catch (_) {
      status.value =
          'Push setup is unavailable. Firebase configuration is required.';
    }
  }

  void _open(dynamic raw) {
    final category = pushCategories.containsKey(raw)
        ? raw as String
        : 'transactional';
    WidgetsBinding.instance.addPostFrameCallback((_) => onOpen(category));
    WidgetsBinding.instance.scheduleFrame();
  }

  Future<String> _installation() async {
    final existing = await tokens.readValue('qb_push_installation');
    if (existing != null) return existing;
    final random = Random.secure();
    final hex = List.generate(
      32,
      (_) => random.nextInt(16).toRadixString(16),
    ).join();
    final id =
        '${hex.substring(0, 8)}-${hex.substring(8, 12)}-${hex.substring(12, 16)}-${hex.substring(16, 20)}-${hex.substring(20)}';
    await tokens.writeValue('qb_push_installation', id);
    return id;
  }

  Future<void> _syncToken(String token) async {
    if (stopped || await tokens.accessToken() == null) return;
    await createTransport(tokens).put(
      '/api/v1/push/devices',
      data: {
        'installation_id': await _installation(),
        'token': token,
        'platform': defaultTargetPlatform == TargetPlatform.iOS
            ? 'ios'
            : 'android',
      },
    );
    status.value =
        'Push notifications enabled: offers, greetings and transactional.';
  }

  Future<void> sync() async {
    if (!ready || stopped) return;
    try {
      if (await tokens.accessToken() == null) {
        status.value = 'Sign in to enable push notifications.';
        return;
      }
      final permission = await FirebaseMessaging.instance
          .getNotificationSettings();
      if (permission.authorizationStatus != AuthorizationStatus.authorized &&
          permission.authorizationStatus != AuthorizationStatus.provisional) {
        status.value =
            'Notification permission is off. Tap Enable notifications.';
        final installation = await tokens.readValue('qb_push_installation');
        if (installation != null)
          await createTransport(
            tokens,
          ).delete('/api/v1/push/devices/$installation');
        return;
      }
      if (defaultTargetPlatform == TargetPlatform.iOS &&
          await FirebaseMessaging.instance.getAPNSToken() == null) {
        status.value =
            'Waiting for Apple push registration. Reopen notifications shortly.';
        return;
      }
      await FirebaseMessaging.instance.register();
    } on DioException catch (e) {
      status.value = e.response?.statusCode == 503
          ? 'Server push delivery is not configured yet.'
          : 'Push registration failed. Tap Enable notifications to retry.';
    } catch (_) {
      status.value =
          'Push registration failed. Tap Enable notifications to retry.';
    }
  }

  Future<void> enable() async {
    stopped = false;
    await initialize();
    if (!ready) return;
    try {
      await FirebaseMessaging.instance.requestPermission(
        alert: true,
        badge: true,
        sound: true,
      );
      await sync();
    } catch (_) {
      status.value = 'Notification permission could not be requested.';
    }
  }

  Future<void> signOut() async {
    stopped = true;
    try {
      final installation = await tokens.readValue('qb_push_installation');
      if (installation != null)
        await createTransport(
          tokens,
        ).delete('/api/v1/push/devices/$installation');
    } catch (_) {
      /* Deleting the provider token also invalidates this registration. */
    }
    if (ready) {
      try {
        await FirebaseMessaging.instance.unregister();
        await local.cancelAll();
      } catch (_) {}
    }
    status.value = 'Sign in to enable push notifications.';
  }

  Future<void> _foreground(RemoteMessage message) async {
    if (defaultTargetPlatform != TargetPlatform.android || stopped) return;
    final category = pushCategories.containsKey(message.data['category'])
        ? message.data['category'] as String
        : 'transactional';
    final notification = message.notification;
    if (notification == null) return;
    await local.show(
      id:
          (message.data['notification_id'] ?? message.messageId ?? '')
              .hashCode &
          0x7fffffff,
      title: notification.title,
      body: notification.body,
      payload: category,
      notificationDetails: NotificationDetails(
        android: AndroidNotificationDetails(
          'quickbuddy_$category',
          pushCategories[category]!,
          icon: 'ic_notification',
          importance: category == 'transactional'
              ? Importance.high
              : Importance.defaultImportance,
          priority: category == 'transactional'
              ? Priority.high
              : Priority.defaultPriority,
          tag: message.data['notification_id'] as String?,
        ),
      ),
    );
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) unawaited(sync());
  }
}
