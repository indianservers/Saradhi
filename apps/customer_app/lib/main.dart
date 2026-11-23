import 'dart:async';
import 'dart:math';
import 'delivery_map.dart';
import 'push_notifications.dart';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/semantics.dart' show SemanticsHandle;
import 'package:flutter_calling/flutter_calling.dart';
import 'package:flutter_core/flutter_core.dart';
import 'package:flutter_design_system/flutter_design_system.dart';
import 'package:flutter_networking/flutter_networking.dart';
import 'package:go_router/go_router.dart';
import 'package:razorpay_flutter/razorpay_flutter.dart';

final tokenStore = SecureTokenStore();
final customerPush = CustomerPushNotifications(tokens: tokenStore,
  onOpen: (category) => router.go('/notifications?category=$category'));
final deliveryCalls = DeliveryCallController(api: createTransport(tokenStore), tokens: tokenStore);
final transportProvider = Provider((ref) => createTransport(tokenStore));
final cartIdStore = ValueNotifier<String?>(null);
final cartCountStore = ValueNotifier<int>(0);
const appEnvironment = String.fromEnvironment('APP_ENV', defaultValue: 'development');
bool get sandboxEnabled => appEnvironment == 'development' || appEnvironment == 'test';

final router = GoRouter(routes: [
  ShellRoute(
    builder: (context, state, child) => CustomerShell(path: state.uri.path, child: child),
    routes: [
      GoRoute(path: '/', builder: (_, __) => const HomeScreen()),
      GoRoute(path: '/onboarding', builder: (_, __) => const OnboardingScreen()),
      GoRoute(path: '/sign-in', builder: (_, __) => const SignInScreen()),
      GoRoute(path: '/restaurants', builder: (_, __) => const BranchesScreen()),
      GoRoute(path: '/restaurant/:id', builder: (_, s) => BranchScreen(id: s.pathParameters['id']!)),
      GoRoute(path: '/search', builder: (_, s) => CatalogScreen(merchantType: s.uri.queryParameters['type'])),
      GoRoute(path: '/cart', builder: (_, __) => const CartScreen()),
      GoRoute(path: '/checkout/address-payment', builder: (_, __) => const CheckoutScreen()),
      GoRoute(path: '/checkout/schedule', builder: (_, __) => const CheckoutScreen()),
      GoRoute(path: '/orders', builder: (_, __) => const OrdersScreen()),
      GoRoute(path: '/orders/:orderId/tracking', builder: (_, s) => TrackingScreen(orderId: s.pathParameters['orderId']!)),
      GoRoute(path: '/orders/:orderId/complete', builder: (_, s) => OrderScreen(orderId: s.pathParameters['orderId']!)),
      GoRoute(path: '/notifications', builder: (_, state) => NotificationsScreen(initialCategory: state.uri.queryParameters['category'])),
      GoRoute(path: '/account', builder: (_, __) => const AccountScreen()),
    ],
  ),
]);

ThemeData customerTheme() => quickbuddyTheme().copyWith(
  scaffoldBackgroundColor: Colors.white,
  navigationBarTheme: const NavigationBarThemeData(
    backgroundColor: Colors.white,
    indicatorColor: Color(0xFFFFEEE5),
    height: 64,
    labelBehavior: NavigationDestinationLabelBehavior.alwaysShow,
  ),
);

SemanticsHandle? webSemantics;
void main() {
  WidgetsFlutterBinding.ensureInitialized();
  if (kIsWeb) webSemantics = WidgetsBinding.instance.ensureSemantics();
  runApp(ProviderScope(child: QuickbuddyApp(
  title: 'Quickbuddy', theme: customerTheme(), router: router,
  builder: (context, child) => DeliveryCallOverlay(controller: deliveryCalls, peerLabel: 'Delivery partner', child: child ?? const SizedBox.shrink()))));
  unawaited(customerPush.initialize());
}

class CustomerShell extends StatelessWidget {
  const CustomerShell({super.key, required this.path, required this.child});
  final String path;
  final Widget child;
  @override
  Widget build(BuildContext context) {
    final selected = path == '/search' ? 1 : path.startsWith('/orders') ? 2 : path == '/account' ? 3 : 0;
    return Scaffold(
      body: SafeArea(child: child),
      bottomNavigationBar: path == '/onboarding' || path == '/sign-in' ? null : NavigationBar(
        height: 65, selectedIndex: selected, backgroundColor: Colors.white,
        indicatorColor: QuickbuddyColors.orange.withValues(alpha: .10),
        onDestinationSelected: (i) => context.go(switch (i) {1 => '/search', 2 => '/orders', 3 => '/account', _ => '/'}),
        destinations: const [
          NavigationDestination(icon: Icon(Icons.home_outlined), label: 'Home'),
          NavigationDestination(icon: Icon(Icons.search), label: 'Search'),
          NavigationDestination(icon: Icon(Icons.receipt_long_outlined), label: 'Orders'),
          NavigationDestination(icon: Icon(Icons.person_outline), label: 'Account'),
        ],
      ),
    );
  }
}

Future<bool> _signedIn() async => await tokenStore.accessToken() != null;
Future<void> _requireSignIn(BuildContext context) async {
  if (!await _signedIn() && context.mounted) await context.push('/sign-in');
}
String _message(Object error) {
  if (error is DioException) {
    final data = error.response?.data;
    if (data is Map && data['error'] is Map && data['error']['message'] is String) return data['error']['message'] as String;
    if (data is Map && data['detail'] is String) return data['detail'] as String;
    if (error.response?.statusCode == 401) return 'Please sign in again to continue.';
    return error.message ?? 'The service is temporarily unavailable.';
  }
  return error.toString();
}
void _snack(BuildContext context, String message) => ScaffoldMessenger.of(context)
  ..hideCurrentSnackBar()
  ..showSnackBar(SnackBar(content: Text(message)));
List<Map<String, dynamic>> _items(dynamic data) => data is Map && data['items'] is List
    ? (data['items'] as List).whereType<Map>().map((x) => Map<String, dynamic>.from(x)).toList()
    : <Map<String, dynamic>>[];
String _uuidKey() {
  final random = Random.secure();
  return List.generate(32, (_) => random.nextInt(16).toRadixString(16)).join();
}
Future<int> _refreshCartCount(Dio api) async {
  if (!await _signedIn()) { cartCountStore.value = 0; return 0; }
  final id = cartIdStore.value ?? await tokenStore.readValue('qb_cart');
  if (id == null) { cartCountStore.value = 0; return 0; }
  cartIdStore.value = id;
  final response = await api.get('/api/v1/carts/$id/items?limit=100');
  final count = _items(response.data).fold<int>(0, (sum, item) => sum + num.parse('${item['quantity']}').ceil());
  cartCountStore.value = count;
  return count;
}
String _windowLabel(BuildContext context, dynamic start, dynamic end) {
  if (start is! String) return 'Scheduled delivery';
  final begins = DateTime.tryParse(start)?.toLocal();
  final ends = end is String ? DateTime.tryParse(end)?.toLocal() : null;
  if (begins == null) return 'Scheduled delivery';
  final localizations = MaterialLocalizations.of(context);
  final date = localizations.formatMediumDate(begins);
  final from = localizations.formatTimeOfDay(TimeOfDay.fromDateTime(begins));
  final to = ends == null ? '' : '–${localizations.formatTimeOfDay(TimeOfDay.fromDateTime(ends))}';
  return '$date · $from$to';
}

class HomeScreen extends ConsumerStatefulWidget {
  const HomeScreen({super.key});
  @override ConsumerState<HomeScreen> createState() => _HomeScreenState();
}
class _HomeScreenState extends ConsumerState<HomeScreen> {
  bool loading = true, addressLoading = false, picksLoading = false, signedIn = false;
  String? error, selectedAddress, activeOrderId;
  List<Map<String, dynamic>> branches = [], picks = [];
  @override void initState() { super.initState(); _load(); }
  Future<void> _load() async {
    try {
      final authenticated = await _signedIn();
      final response = await ref.read(transportProvider).get('/api/v1/merchants/branches?limit=12');
      if (mounted) setState(() { branches = _items(response.data); signedIn = authenticated; loading = false; error = null; });
      unawaited(_refreshCartCount(ref.read(transportProvider)).catchError((_) => 0));
    } catch (e) { if (mounted) setState(() { loading = false; error = _message(e); }); }
    unawaited(_loadAddress());
    unawaited(_loadActiveOrder());
  }
  Future<void> _loadAddress() async {
    if (!await _signedIn()) return;
    try {
      final api = ref.read(transportProvider);
      final savedId = await tokenStore.readValue('qb_home_address');
      final rows = _items((await api.get('/api/v1/addresses?limit=50')).data);
      if (!mounted || rows.isEmpty) return;
      final address = rows.firstWhere((a) => a['id'] == savedId, orElse: () => rows.first);
      await tokenStore.writeValue('qb_home_address', address['id'] as String);
      setState(() => selectedAddress = '${address['label']} · ${address['address_text']}');
      unawaited(_loadRecommendations(address['city_id'].toString()));
    } catch (_) { /* A public home remains usable when personal address lookup fails. */ }
  }
  Future<void> _loadRecommendations(String cityId) async {
    if (!await _signedIn()) return;
    if (mounted) setState(() => picksLoading = true);
    try {
      final response = await ref.read(transportProvider).post('/api/v1/ai/recommendations/products', data: {'city_id': cityId, 'limit': 8});
      if (mounted) setState(() { picks = _items(response.data); picksLoading = false; });
    } catch (_) { if (mounted) setState(() => picksLoading = false); }
  }
  Future<void> _loadActiveOrder() async {
    if (!await _signedIn()) return;
    try {
      final rows = _items((await ref.read(transportProvider).get('/api/v1/orders?limit=10')).data);
      final active = rows.where((o) => const {'confirmed', 'preparing', 'accepted', 'in_transit'}.contains(o['status']));
      if (mounted) setState(() => activeOrderId = active.isEmpty ? null : active.first['id']?.toString());
    } catch (_) { /* Home discovery does not wait for order history. */ }
  }
  Future<void> _chooseAddress() async {
    if (!await _signedIn()) { if (mounted) await context.push('/sign-in'); await _loadAddress(); return; }
    setState(() => addressLoading = true);
    try {
      final rows = _items((await ref.read(transportProvider).get('/api/v1/addresses?limit=50')).data);
      if (!mounted) return;
      if (rows.isEmpty) { await context.push('/account'); await _loadAddress(); return; }
      final selected = await showModalBottomSheet<Map<String, dynamic>>(context: context, useRootNavigator: true, showDragHandle: true, builder: (ctx) => SafeArea(child: ListView(shrinkWrap: true, padding: const EdgeInsets.all(16), children: [const Text('Deliver to', style: TextStyle(fontSize: 18, fontWeight: FontWeight.w700)), const SizedBox(height: 8), ...rows.map((a) => ListTile(leading: const Icon(Icons.location_on_outlined), title: Text('${a['label']}'), subtitle: Text('${a['address_text']}'), onTap: () => Navigator.pop(ctx, a))), TextButton.icon(onPressed: () => Navigator.pop(ctx, <String, dynamic>{'manage': true}), icon: const Icon(Icons.add), label: const Text('Manage addresses'))])));
      if (selected?['manage'] == true) {
        if (!mounted) return;
        await context.push('/account');
        await _loadAddress();
      } else if (selected != null) {
        await tokenStore.writeValue('qb_home_address', selected['id'] as String);
        if (mounted) setState(() => selectedAddress = '${selected['label']} · ${selected['address_text']}');
        unawaited(_loadRecommendations(selected['city_id'].toString()));
      }
    } catch (e) { if (mounted) _snack(context, _message(e)); }
    finally { if (mounted) setState(() => addressLoading = false); }
  }
  void _browseType(String type) => context.push('/search?type=$type');
  @override Widget build(BuildContext context) => RefreshIndicator(onRefresh: _load, child: ListView(padding: const EdgeInsets.fromLTRB(16, 8, 16, 22), children: [
    Row(children: [InkWell(onTap: () => context.push('/onboarding'), child: const QbBrand()), const Spacer(), ValueListenableBuilder<int>(valueListenable: cartCountStore, builder: (_, count, __) => Semantics(label: 'Your cart, $count item${count == 1 ? '' : 's'}', button: true, onTap: () => context.push('/cart'), excludeSemantics: true, child: IconButton(tooltip: 'Your cart', onPressed: () => context.push('/cart'), icon: Badge(isLabelVisible: count > 0, label: Text('$count'), child: const Icon(Icons.shopping_bag_outlined))))), IconButton(tooltip: 'Account', onPressed: () => context.go('/account'), icon: const Icon(Icons.person_outline))]),
    Row(children: [Expanded(child: InkWell(onTap: _chooseAddress,
      borderRadius: BorderRadius.circular(12), child: Row(children: [
        const Icon(Icons.location_on_rounded, color: QuickbuddyColors.orange, size: 20),
        const SizedBox(width: 5),
        Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          const Text('Deliver to', style: TextStyle(fontSize: 10, color: QuickbuddyColors.muted)),
          Text(addressLoading ? 'Loading address...' : selectedAddress ?? 'Choose your location',
            maxLines: 1, overflow: TextOverflow.ellipsis,
            style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w700)),
        ])),
        const Icon(Icons.keyboard_arrow_down, size: 18),
      ])))]),
    const SizedBox(height: 10),
    InkWell(onTap: () => context.go('/search'), child: IgnorePointer(child: TextField(decoration: InputDecoration(prefixIcon: const Icon(Icons.search), hintText: 'Search restaurants, products…', filled: true, fillColor: Colors.white, border: OutlineInputBorder(borderRadius: BorderRadius.circular(14), borderSide: const BorderSide(color: QuickbuddyColors.line)))))),
    const SizedBox(height: 12),
    Row(children: [
      _HomeCategory(icon: Icons.restaurant, title: 'Food', tint: QuickbuddyColors.orange, onTap: () => _browseType('food')),
      _HomeCategory(icon: Icons.shopping_basket, title: 'Groceries', tint: QuickbuddyColors.green, onTap: () => _browseType('grocery')),
      _HomeCategory(icon: Icons.medical_services, title: 'Medicines', tint: QuickbuddyColors.violet, onTap: () => _browseType('pharmacy')),
      _HomeCategory(icon: Icons.local_mall, title: 'Essentials', tint: QuickbuddyColors.blue, onTap: () => _browseType('retail')),
    ]),
    const SizedBox(height: 12),
    _PromotionCard(onTap: () => context.go('/restaurants')),
    if (activeOrderId != null) ...[
      const SizedBox(height: 14),
      Card(child: ListTile(leading: const CircleAvatar(backgroundColor: Color(0xFFEAF8F1), child: Icon(Icons.delivery_dining, color: QuickbuddyColors.green)), title: const Text('Your order is in progress', style: TextStyle(fontWeight: FontWeight.w700)), subtitle: Text('Order ${activeOrderId!}', maxLines: 1, overflow: TextOverflow.ellipsis), trailing: const Icon(Icons.chevron_right), onTap: () => context.push('/orders/$activeOrderId/tracking'))),
    ],
    const SizedBox(height: 14),
    QbSectionTitle('Top merchants near you', action: 'See all', onAction: () => context.go('/restaurants')),
    if (loading) const _MerchantSkeletonRow()
    else if (error != null) _InfoCard(text: error!, action: TextButton(onPressed: _load, child: const Text('Retry')))
    else if (branches.isEmpty) const _InfoCard(text: 'No accepting merchants are available yet. Try again later.')
    else SizedBox(height: 178, child: ListView.separated(scrollDirection: Axis.horizontal, itemCount: branches.length.clamp(0, 12), separatorBuilder: (_, __) => const SizedBox(width: 10), itemBuilder: (context, index) => _MerchantTile(branch: branches[index]))),
    if (picksLoading || picks.isNotEmpty) ...[
      const SizedBox(height: 14),
      const QbSectionTitle('Quickbuddy picks'),
      const Text('Available nearby · deterministic suggestions, not personal-history predictions.', style: TextStyle(fontSize: 10, color: QuickbuddyColors.muted)),
      const SizedBox(height: 7),
      if (picksLoading) const _MerchantSkeletonRow() else SizedBox(height: 116, child: ListView.separated(scrollDirection: Axis.horizontal, itemCount: picks.length, separatorBuilder: (_, __) => const SizedBox(width: 8), itemBuilder: (context, index) {
        final item = picks[index];
        return SizedBox(width: 245, child: Card(child: ListTile(leading: const Icon(Icons.recommend_outlined, color: QuickbuddyColors.violet), title: Text('${item['product']} · ${item['variant']}', maxLines: 1, overflow: TextOverflow.ellipsis), subtitle: Text('${item['currency']} ${item['price']} · ${item['available_quantity']} available'), onTap: () => context.push('/restaurant/${item['branch_id']}'))));
      })),
    ],
    const SizedBox(height: 8),
    TextButton.icon(onPressed: () => context.push('/notifications'), icon: const Icon(Icons.notifications_outlined), label: const Text('Live notifications')),
    QbSectionTitle('Explore more', action: 'Browse', onAction: () => context.go('/restaurants')),
    Wrap(spacing: 8, runSpacing: 8, children: [
      _ExploreTile(icon: Icons.local_florist_outlined, label: 'Fresh produce', onTap: () => _browseType('grocery')),
      _ExploreTile(icon: Icons.health_and_safety_outlined, label: 'Health & wellness', onTap: () => _browseType('pharmacy')),
      _ExploreTile(icon: Icons.home_outlined, label: 'Home essentials', onTap: () => _browseType('retail')),
    ]),
    const SizedBox(height: 14),
    if (selectedAddress == null) TextButton.icon(onPressed: () async { await context.push(signedIn ? '/account' : '/sign-in'); if (mounted) await _load(); }, icon: Icon(signedIn ? Icons.add_location_alt_outlined : Icons.lock_outline), label: Text(signedIn ? 'Add a saved delivery address' : 'Sign in for saved addresses and orders')),
  ]));
}

class _HomeCategory extends StatelessWidget {
  const _HomeCategory({required this.icon, required this.title, required this.tint, required this.onTap});
  final IconData icon; final String title; final Color tint; final VoidCallback onTap;
  @override Widget build(BuildContext context) => Expanded(child: Semantics(button: true, label: 'Browse $title', child: InkWell(onTap: onTap, borderRadius: BorderRadius.circular(13), child: Padding(padding: const EdgeInsets.symmetric(vertical: 4), child: Column(children: [Container(width: 48, height: 48, decoration: BoxDecoration(color: tint.withValues(alpha: .11), borderRadius: BorderRadius.circular(14)), child: Icon(icon, color: tint)), const SizedBox(height: 5), Text(title, maxLines: 1, style: const TextStyle(fontSize: 10, fontWeight: FontWeight.w600))])))));
}

class _PromotionCard extends StatelessWidget {
  const _PromotionCard({required this.onTap}); final VoidCallback onTap;
  @override Widget build(BuildContext context) => Semantics(button: true, label: 'Browse nearby merchants', child: InkWell(onTap: onTap, borderRadius: BorderRadius.circular(15), child: ClipRRect(borderRadius: BorderRadius.circular(15), child: SizedBox(height: 142, child: Stack(fit: StackFit.expand, children: [
    Image.asset('packages/flutter_design_system/assets/images/burger.webp', fit: BoxFit.cover),
    Container(color: const Color(0x770E0B20)),
    Padding(padding: const EdgeInsets.all(15), child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisAlignment: MainAxisAlignment.center, children: [
      const Text('Cravings? We’ll be there.', style: TextStyle(color: Colors.white, fontSize: 19, fontWeight: FontWeight.w800)),
      const SizedBox(height: 5), const Text('Discover local favorites for today.', style: TextStyle(color: Colors.white, fontSize: 11)),
      const SizedBox(height: 10), FilledButton.tonal(onPressed: onTap, child: const Text('Browse now')),
    ])),
  ])))));
}

class _MerchantTile extends StatelessWidget {
  const _MerchantTile({required this.branch}); final Map<String, dynamic> branch;
  @override Widget build(BuildContext context) => SizedBox(width: 148, child: Semantics(button: true, label: 'Open ${branch['name']}', child: InkWell(onTap: () => context.push('/restaurant/${branch['id']}'), borderRadius: BorderRadius.circular(13), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
    ClipRRect(borderRadius: BorderRadius.circular(12), child: Image.asset('packages/flutter_design_system/assets/images/${_branchImage(branch)}.webp', width: 148, height: 102, fit: BoxFit.cover)),
    const SizedBox(height: 6), Text('${branch['name']}', maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w700)),
    const SizedBox(height: 2), const Text('Accepting orders', style: TextStyle(fontSize: 10, color: QuickbuddyColors.muted)),
  ]))));
}
String _branchImage(Map<String, dynamic> branch) => switch (branch['merchant_type']) { 'grocery' => 'produce', 'retail' => 'pizza', 'pharmacy' => 'curry', 'parcel' => 'rider', _ => 'curry' };

class _ExploreTile extends StatelessWidget {
  const _ExploreTile({required this.icon, required this.label, required this.onTap}); final IconData icon; final String label; final VoidCallback onTap;
  @override Widget build(BuildContext context) => ActionChip(avatar: Icon(icon, size: 17, color: QuickbuddyColors.violet), label: Text(label), onPressed: onTap);
}
class _MerchantSkeletonRow extends StatelessWidget {
  const _MerchantSkeletonRow();
  @override Widget build(BuildContext context) => SizedBox(height: 174, child: ListView.separated(scrollDirection: Axis.horizontal, itemCount: 3, separatorBuilder: (_, __) => const SizedBox(width: 10), itemBuilder: (_, __) => SizedBox(width: 148, child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [Container(height: 102, decoration: BoxDecoration(color: QuickbuddyColors.line, borderRadius: BorderRadius.circular(12))), const SizedBox(height: 8), Container(height: 10, width: 110, color: QuickbuddyColors.line), const SizedBox(height: 6), Container(height: 8, width: 75, color: QuickbuddyColors.line)]))));
}

class _CartSummaryBar extends StatelessWidget {
  const _CartSummaryBar({required this.count, required this.onTap});
  final int count;
  final VoidCallback onTap;
  @override
  Widget build(BuildContext context) => Material(
    color: Colors.white,
    elevation: 6,
    child: SafeArea(top: false, child: Padding(
      padding: const EdgeInsets.fromLTRB(16, 9, 16, 8),
      child: SizedBox(height: 46, child: FilledButton(
        onPressed: onTap,
        style: FilledButton.styleFrom(backgroundColor: QuickbuddyColors.orange, shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12))),
        child: Row(children: [Text('$count item${count == 1 ? '' : 's'} in cart', style: const TextStyle(fontWeight: FontWeight.w700)), const Spacer(), const Text('View cart'), const SizedBox(width: 7), const Icon(Icons.arrow_forward, size: 17)]),
      )),
    )),
  );
}

class BranchesScreen extends ConsumerStatefulWidget {
  const BranchesScreen({super.key});
  @override ConsumerState<BranchesScreen> createState() => _BranchesScreenState();
}
class _BranchesScreenState extends ConsumerState<BranchesScreen> {
  bool loading = true, loadingMore = false; String? error, nextCursor; List<Map<String, dynamic>> branches = [];
  @override void initState() { super.initState(); _load(); }
  Future<void> _load({bool more = false}) async {
    if (more && (nextCursor == null || loadingMore)) return;
    setState(() { if (more) { loadingMore = true; } else { loading = true; error = null; } });
    try {
      final response = await ref.read(transportProvider).get('/api/v1/merchants/branches', queryParameters: {'limit': 50, if (more) 'cursor': nextCursor});
      final batch = _items(response.data);
      if (mounted) setState(() { branches = more ? [...branches, ...batch] : batch; nextCursor = response.data['next_cursor'] as String?; loading = false; loadingMore = false; error = null; });
    } catch (e) { if (mounted) setState(() { loading = false; loadingMore = false; error = _message(e); }); }
  }
  @override Widget build(BuildContext context) => ListView(padding: const EdgeInsets.all(16), children: [const _PageHeader(title: 'Local merchants', subtitle: 'Accepting orders from the Quickbuddy network'), if (loading) const _MerchantSkeletonRow() else if (error != null && branches.isEmpty) _InfoCard(text: error!, action: TextButton(onPressed: _load, child: const Text('Retry'))) else if (branches.isEmpty) const _InfoCard(text: 'No merchants are open for orders right now.') else ...branches.map((b) => _BranchCard(branch: b)), if (loadingMore) const Center(child: CircularProgressIndicator()), if (nextCursor != null) TextButton(onPressed: () => _load(more: true), child: const Text('Load more merchants'))]);
}

class _BranchCard extends StatelessWidget {
  const _BranchCard({required this.branch}); final Map<String, dynamic> branch;
  @override Widget build(BuildContext context) => Card(child: ListTile(
    contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 5),
    leading: ClipRRect(borderRadius: BorderRadius.circular(10), child: Image.asset('packages/flutter_design_system/assets/images/${_branchImage(branch)}.webp', width: 68, height: 62, fit: BoxFit.cover)),
    title: Text('${branch['name'] ?? 'Merchant'}', style: const TextStyle(fontWeight: FontWeight.w700)),
    subtitle: Text('Verified merchant · ${branch['status'] ?? 'available'}'),
    trailing: const Icon(Icons.chevron_right), onTap: () => context.push('/restaurant/${branch['id']}'),
  ));
}

class BranchScreen extends ConsumerStatefulWidget {
  const BranchScreen({super.key, required this.id}); final String id;
  @override ConsumerState<BranchScreen> createState() => _BranchScreenState();
}
class _BranchScreenState extends ConsumerState<BranchScreen> {
  Map<String, dynamic>? compliance;
  bool loading = true; String? error; String branchName = 'Merchant menu', merchantType = 'food'; List<Map<String, dynamic>> products = [];
  @override void initState() { super.initState(); _load(); }
  Future<void> _load() async {
    if (!await _signedIn()) { if (mounted) setState(() { loading = false; error = 'Sign in to load current products and prices.'; }); return; }
    try { final summary = await ref.read(transportProvider).get('/api/v1/compliance/restaurant/${widget.id}/public'); compliance = Map<String, dynamic>.from(summary.data as Map); final r = await ref.read(transportProvider).get('/api/v1/catalog/products', queryParameters: {'branch_id': widget.id, 'limit': 50}); if (mounted) setState(() { products = _items(r.data); if (products.isNotEmpty) { branchName = products.first['branch_name']?.toString() ?? branchName; merchantType = products.first['merchant_type']?.toString() ?? merchantType; } loading = false; error = null; }); }
    catch (e) { if (mounted) setState(() { loading = false; error = _message(e); }); }
  }
  Future<void> _add(Map<String, dynamic> product) async {
    try {
      await _requireSignIn(context);
      final dio = ref.read(transportProvider);
      String? cartId = cartIdStore.value;
      cartId ??= await tokenStore.readValue('qb_cart');
      if (cartId == null) {
        final c = await dio.post('/api/v1/carts');
        cartId = c.data['id'] as String;
        await tokenStore.writeValue('qb_cart', cartId);
        cartIdStore.value = cartId;
      }
      final windows = _items((await dio.get('/api/v1/merchants/branches/${widget.id}/windows?limit=30')).data);
      windows.sort((a, b) => DateTime.parse('${a['starts_at']}').compareTo(DateTime.parse('${b['starts_at']}')));
      if (windows.isEmpty) throw Exception('This merchant has no future delivery windows configured.');
      final addresses = _items((await dio.get('/api/v1/addresses?limit=50')).data);
      final lastMethod = await tokenStore.readValue('qb_last_delivery_method');
      final lastAddressId = await tokenStore.readValue('qb_home_address');
      final lastWindowId = await tokenStore.readValue('qb_last_window_${widget.id}');
      if (!mounted) return;
      String method = addresses.isNotEmpty && lastMethod == 'courier' ? 'courier' : 'pickup';
      String? addressId = addresses.isEmpty ? null : addresses.firstWhere((a) => a['id'] == lastAddressId, orElse: () => addresses.first)['id'] as String;
      String windowId = windows.firstWhere((w) => w['id'] == lastWindowId, orElse: () => windows.first)['id'] as String;
      String preparationNotes = '';
      final chosen = await showModalBottomSheet<Map<String, dynamic>>(context: context, useRootNavigator: true, showDragHandle: true, builder: (ctx) {
        return StatefulBuilder(builder: (ctx, update) => SafeArea(child: ListView(padding: const EdgeInsets.all(16), shrinkWrap: true, children: [
          const Text('Choose a delivery option', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 18)),
          RadioListTile<String>(value: 'pickup', groupValue: method, onChanged: (v) => update(() => method = v!), title: const Text('Pickup'), subtitle: const Text('Collect from the merchant')),
          if (addresses.isNotEmpty) RadioListTile<String>(value: 'courier', groupValue: method, onChanged: (v) => update(() => method = v!), title: const Text('Courier delivery'), subtitle: const Text('Serviceability is checked at checkout')),
          if (method == 'courier') ...addresses.map((a) => RadioListTile<String>(value: a['id'] as String, groupValue: addressId, onChanged: (v) => update(() => addressId = v), title: Text('${a['label']}'), subtitle: Text('${a['address_text']}'))),
          const SizedBox(height: 8), const Text('Select a future merchant window', style: TextStyle(fontWeight: FontWeight.w700)),
          ...windows.map((w) => RadioListTile<String>(value: w['id'] as String, groupValue: windowId, onChanged: (v) => update(() => windowId = v!), title: Text(_windowLabel(context, w['starts_at'], w['ends_at'])), subtitle: const Text('Local time'))),
          TextField(maxLength: 500, maxLines: 2, decoration: const InputDecoration(labelText: 'Preparation instructions for this item'), onChanged: (value) => preparationNotes = value),
          FilledButton(onPressed: method == 'courier' && addressId == null ? null : () => Navigator.pop(ctx, {'window_id': windowId, 'delivery_method': method, 'address_id': method == 'courier' ? addressId : null, 'preparation_notes': preparationNotes.trim()}), child: const Text('Add to cart')),
        ])));
      });
      if (chosen == null) return;
      await dio.post('/api/v1/carts/$cartId/items', data: {'branch_id': widget.id, 'variant_id': product['variant_id'], 'quantity': 1, ...chosen});
      await tokenStore.writeValue('qb_last_delivery_method', chosen['delivery_method'] as String);
      if (chosen['address_id'] is String) await tokenStore.writeValue('qb_home_address', chosen['address_id'] as String);
      await tokenStore.writeValue('qb_last_window_${widget.id}', chosen['window_id'] as String);
      await _refreshCartCount(dio);
      if (mounted) _snack(context, '${product['name']} added to your cart.');
    } catch (e) { if (mounted) _snack(context, _message(e)); }
  }
  @override Widget build(BuildContext context) => Column(children: [
    Expanded(child: ListView(padding: const EdgeInsets.all(16), children: [
    _PageHeader(title: branchName, subtitle: 'Current catalogue · prices checked again at checkout'),
    if (compliance?['available'] == true) Card(child: ExpansionTile(
      leading: const Icon(Icons.verified_outlined),
      title: Text('FSSAI ${compliance!['fssai_number']}'),
      subtitle: Text('${compliance!['fssai_authorisation_type'] ?? ''} · ${compliance!['fssai_perpetual'] == true ? 'Perpetual validity' : 'Valid until ${compliance!['fssai_expires_on'] ?? 'See certificate'}'}'),
      children: [ListTile(
        title: Text('${compliance!['fssai_holder_name'] ?? compliance!['legal_name']}'),
        subtitle: Text('Issuing authority: ${compliance!['fssai_issuing_authority'] ?? ''}\nIssue date: ${compliance!['fssai_issued_on'] ?? ''}\nLicensed premises: ${compliance!['fssai_premises_address'] ?? compliance!['operating_address']}\nFood activities: ${compliance!['fssai_activities'] ?? ''}\nReviewed by Quickbuddy: ${compliance!['fssai_verified_on'] ?? ''}\nCustomer care: ${compliance!['customer_care_phone']} · ${compliance!['customer_care_email']}\nGrievance: ${compliance!['grievance_contact']}\nRefunds: ${compliance!['refund_terms']}'),
      )],
    )),
    if (compliance?['applicable'] == true && compliance?['available'] != true) const _InfoCard(text: 'This restaurant is awaiting current compliance approval. Ordering is paused.'),
    if (products.isNotEmpty) ClipRRect(borderRadius: BorderRadius.circular(14), child: Image.asset('packages/flutter_design_system/assets/images/${_branchImage({'merchant_type': merchantType})}.webp', height: 124, width: double.infinity, fit: BoxFit.cover)),
    if (products.isNotEmpty) const SizedBox(height: 10),
    const SizedBox(height: 10),
    if (loading) const _MerchantSkeletonRow() else if (error != null) _InfoCard(text: error!, action: TextButton(onPressed: error!.startsWith('Sign in') ? () => context.push('/sign-in').then((_) => _load()) : _load, child: Text(error!.startsWith('Sign in') ? 'Sign in' : 'Retry'))) else if (products.isEmpty) const _InfoCard(text: 'No currently priced, in-stock products are available for this branch.') else ...products.map((p) => Card(child: ListTile(
      leading: const CircleAvatar(backgroundColor: Color(0xFFF0EDFF), child: Icon(Icons.inventory_2_outlined, color: QuickbuddyColors.violet)),
      title: Text('${p['name']} · ${p['variant_name']}', style: const TextStyle(fontWeight: FontWeight.w700)),
      subtitle: Text('${p['available_quantity']} ${p['unit']} available · ${p['currency']} ${p['unit_price']}'),
      trailing: IconButton(onPressed: () => _add(p), icon: const Icon(Icons.add_circle, color: QuickbuddyColors.orange)),
    ))),
    OutlinedButton.icon(onPressed: () => context.push('/cart'), icon: const Icon(Icons.shopping_bag_outlined), label: const Text('View cart')),
    ])),
    ValueListenableBuilder<int>(valueListenable: cartCountStore, builder: (context, count, _) => count == 0 ? const SizedBox.shrink() : _CartSummaryBar(count: count, onTap: () => context.push('/cart'))),
  ]);
}

class CatalogScreen extends ConsumerStatefulWidget {
  const CatalogScreen({super.key, this.merchantType});
  final String? merchantType;
  @override ConsumerState<CatalogScreen> createState() => _CatalogScreenState();
}
class _CatalogScreenState extends ConsumerState<CatalogScreen> {
  final search = TextEditingController(); Timer? debounce; CancelToken? requestCancel; bool loading = false, loadingMore = false; String? error, selectedType, nextCursor; List<Map<String, dynamic>> products = [];
  @override void initState() { super.initState(); selectedType = widget.merchantType; _load(); }
  @override void dispose() { debounce?.cancel(); requestCancel?.cancel('Search screen disposed'); search.dispose(); super.dispose(); }
  Future<void> _load() async {
    if (!await _signedIn()) { if (mounted) setState(() { error = 'Sign in to search current products and prices.'; loading = false; }); return; }
    requestCancel?.cancel('New search query');
    final cancel = CancelToken();
    requestCancel = cancel;
    setState(() { loading = true; loadingMore = false; error = null; nextCursor = null; });
    try { final r = await ref.read(transportProvider).get('/api/v1/catalog/products', cancelToken: cancel, queryParameters: {'q': search.text.trim().isEmpty ? null : search.text.trim(), 'merchant_type': selectedType, 'limit': 50}); if (mounted && !cancel.isCancelled) setState(() { products = _items(r.data); nextCursor = r.data['next_cursor'] as String?; loading = false; }); }
    on DioException catch (e) { if (!CancelToken.isCancel(e) && mounted) setState(() { error = _message(e); loading = false; }); }
    catch (e) { if (mounted) setState(() { error = _message(e); loading = false; }); }
  }
  Future<void> _loadMore() async {
    if (nextCursor == null || loadingMore || loading) return;
    setState(() => loadingMore = true);
    final cancel = CancelToken();
    requestCancel = cancel;
    try {
      final r = await ref.read(transportProvider).get('/api/v1/catalog/products', cancelToken: cancel, queryParameters: {'q': search.text.trim().isEmpty ? null : search.text.trim(), 'merchant_type': selectedType, 'cursor': nextCursor, 'limit': 50});
      if (mounted && !cancel.isCancelled) setState(() { products = [...products, ..._items(r.data)]; nextCursor = r.data['next_cursor'] as String?; loadingMore = false; });
    } on DioException catch (e) { if (!CancelToken.isCancel(e) && mounted) setState(() { loadingMore = false; error = _message(e); }); }
    catch (e) { if (mounted) setState(() { loadingMore = false; error = _message(e); }); }
  }
  @override Widget build(BuildContext context) => ListView(padding: const EdgeInsets.all(16), children: [
    const _PageHeader(title: 'Search', subtitle: 'Merchants and products available now'),
    TextField(controller: search, onChanged: (_) { requestCancel?.cancel('Search changed'); debounce?.cancel(); debounce = Timer(const Duration(milliseconds: 300), _load); }, onSubmitted: (_) => _load(), decoration: InputDecoration(prefixIcon: const Icon(Icons.search), hintText: 'Search products and merchants', suffixIcon: IconButton(tooltip: 'Clear search', icon: const Icon(Icons.close), onPressed: () { search.clear(); _load(); }))),
    const SizedBox(height: 8),
    SizedBox(height: 40, child: ListView(scrollDirection: Axis.horizontal, children: [
      _SearchFilter(label: 'All', value: null, selected: selectedType, onTap: (v) => setState(() { selectedType = v; _load(); })),
      _SearchFilter(label: 'Food', value: 'food', selected: selectedType, onTap: (v) => setState(() { selectedType = v; _load(); })),
      _SearchFilter(label: 'Groceries', value: 'grocery', selected: selectedType, onTap: (v) => setState(() { selectedType = v; _load(); })),
      _SearchFilter(label: 'Medicines', value: 'pharmacy', selected: selectedType, onTap: (v) => setState(() { selectedType = v; _load(); })),
      _SearchFilter(label: 'Essentials', value: 'retail', selected: selectedType, onTap: (v) => setState(() { selectedType = v; _load(); })),
    ])),
    const SizedBox(height: 12),
    if (loading) const _MerchantSkeletonRow() else if (error != null && products.isEmpty) _InfoCard(text: error!, action: TextButton(onPressed: error!.startsWith('Sign in') ? () => context.push('/sign-in').then((_) => _load()) : _load, child: Text(error!.startsWith('Sign in') ? 'Sign in' : 'Retry'))) else if (products.isEmpty) _InfoCard(text: 'No matching products. Try another search or clear the filter.', action: TextButton(onPressed: () { search.clear(); setState(() => selectedType = null); _load(); }, child: const Text('Clear filters'))) else ...products.map((p) => Card(child: ListTile(leading: const Icon(Icons.shopping_basket_outlined, color: QuickbuddyColors.violet), title: Text('${p['name']} · ${p['variant_name']}'), subtitle: Text('${p['branch_name']} · ${p['currency']} ${p['unit_price']} · ${p['available_quantity']} ${p['unit']} left'), onTap: () => context.push('/restaurant/${p['branch_id']}')))),
    if (products.isNotEmpty && nextCursor != null) Center(child: loadingMore ? const CircularProgressIndicator() : TextButton(onPressed: _loadMore, child: const Text('Load more products'))),
  ]);
}

class _SearchFilter extends StatelessWidget {
  const _SearchFilter({required this.label, required this.value, required this.selected, required this.onTap});
  final String label; final String? value; final String? selected; final ValueChanged<String?> onTap;
  @override Widget build(BuildContext context) { final active = selected == value; return Padding(padding: const EdgeInsets.only(right: 6), child: ChoiceChip(label: Text(label, style: TextStyle(fontSize: 11, color: active ? Colors.white : QuickbuddyColors.ink)), selected: active, onSelected: (_) => onTap(value), selectedColor: QuickbuddyColors.orange, side: BorderSide(color: active ? QuickbuddyColors.orange : QuickbuddyColors.line))); }
}

class CartScreen extends ConsumerStatefulWidget {
  const CartScreen({super.key});
  @override ConsumerState<CartScreen> createState() => _CartScreenState();
}
class _CartScreenState extends ConsumerState<CartScreen> {
  bool loading = true, editing = false, quantityUpdating = false; String? error, cartId; List<Map<String, dynamic>> lines = []; int version = 1;
  @override void initState() { super.initState(); _load(); }
  Future<void> _load() async {
    if (!await _signedIn()) { if (mounted) setState(() { loading = false; error = 'Sign in to access your saved cart.'; }); return; }
    try {
      final dio = ref.read(transportProvider); cartId = cartIdStore.value ?? await tokenStore.readValue('qb_cart');
      if (cartId == null) { if (mounted) setState(() { loading = false; lines = []; }); return; }
      final responses = await Future.wait([dio.get('/api/v1/carts/$cartId'), dio.get('/api/v1/carts/$cartId/items?limit=100')]);
      version = responses[0].data['version'] as int;
      final r = responses[1];
      final loadedLines = _items(r.data);
      cartCountStore.value = loadedLines.fold<int>(0, (sum, item) => sum + num.parse('${item['quantity']}').ceil());
      if (mounted) setState(() { lines = loadedLines; loading = false; error = null; });
    } catch (e) { if (mounted) setState(() { loading = false; error = _message(e); }); }
  }
  Future<void> _remove(Map<String, dynamic> item) async {
    if (editing) return;
    setState(() => editing = true);
    try { await ref.read(transportProvider).delete('/api/v1/carts/$cartId/items/${item['id']}'); await _load(); }
    catch (e) { if (mounted) _snack(context, _message(e)); }
    finally { if (mounted) setState(() => editing = false); }
  }
  final _quantityChanges = <({String itemId, int delta})>[];
  Future<void> _changeQuantity(Map<String, dynamic> item, int delta) async {
    if (editing && !quantityUpdating) return;
    _quantityChanges.add((itemId: item['id'].toString(), delta: delta));
    if (editing) return;
    setState(() { editing = true; quantityUpdating = true; });
    try {
      // Serialize every tap against the latest server quantity and cart version.
      // Keeping the controls enabled lets rapid taps enter this queue.
      while (_quantityChanges.isNotEmpty && mounted) {
        final change = _quantityChanges.removeAt(0);
        final matches = lines.where((line) => line['id'].toString() == change.itemId);
        if (matches.isEmpty) continue;
        final next = num.parse('${matches.first['quantity']}').toDouble() + change.delta;
        final api = ref.read(transportProvider);
        if (next <= 0) {
          await api.delete('/api/v1/carts/$cartId/items/${change.itemId}');
        } else {
          final response = await api.patch('/api/v1/carts/$cartId/items/${change.itemId}',
            data: {'quantity': next, 'expected_version': version});
          version = response.data['version'] as int? ?? version + 1;
        }
        await _load();
        if (error != null) throw StateError(error!);
      }
    } catch (e) {
      _quantityChanges.clear();
      if (mounted) _snack(context, 'Cart update stopped: ${_message(e)}');
      await _load();
    } finally {
      if (mounted) setState(() { editing = false; quantityUpdating = false; });
    }
  }
  @override Widget build(BuildContext context) => ListView(padding: const EdgeInsets.all(16), children: [
    _PageHeader(title: 'Your cart', subtitle: 'Items can come from multiple merchants'),
    if (editing) const LinearProgressIndicator(semanticsLabel: 'Updating cart'),
    if (loading) const Center(child: CircularProgressIndicator()) else if (error != null) _InfoCard(text: error!, action: TextButton(onPressed: error!.startsWith('Sign in') ? () => context.push('/sign-in').then((_) => _load()) : _load, child: Text(error!.startsWith('Sign in') ? 'Sign in' : 'Retry'))) else if (lines.isEmpty) const _InfoCard(text: 'Your cart is empty. Browse merchants to add an item.') else ...[
      ..._groupedLines().entries.map((group) => Card(child: ExpansionTile(
        initiallyExpanded: true,
        title: Text(group.value.first['branch_name']?.toString() ?? 'Merchant', style: const TextStyle(fontWeight: FontWeight.w700)),
        subtitle: Text('${group.value.length} item${group.value.length == 1 ? '' : 's'} · ${group.value.first['delivery_method']} · ${_windowLabel(context, group.value.first['window_starts_at'], group.value.first['window_ends_at'])}${group.value.first['delivery_address'] == null ? '' : '\n${group.value.first['delivery_address']}'}', maxLines: 2, overflow: TextOverflow.ellipsis),
        children: group.value.map((line) => ListTile(
          dense: true,
          leading: const Icon(Icons.shopping_bag_outlined, color: QuickbuddyColors.orange),
          title: Text('${line['product_name'] ?? 'Product'} · ${line['variant_name'] ?? ''}', maxLines: 1, overflow: TextOverflow.ellipsis),
          subtitle: Text('Qty ${line['quantity']}${(line['preparation_notes'] ?? '').toString().isEmpty ? '' : '\n${line['preparation_notes']}'}'),
          trailing: SizedBox(width: 144, child: Row(mainAxisAlignment: MainAxisAlignment.end, children: [
            IconButton(tooltip: 'Decrease quantity', onPressed: editing && !quantityUpdating ? null : () => _changeQuantity(line, -1), icon: const Icon(Icons.remove_circle_outline, size: 20)),
            IconButton(tooltip: 'Increase quantity', onPressed: editing && !quantityUpdating ? null : () => _changeQuantity(line, 1), icon: const Icon(Icons.add_circle_outline, color: QuickbuddyColors.orange, size: 20)),
            IconButton(tooltip: 'Remove item', onPressed: editing ? null : () => _remove(line), icon: const Icon(Icons.delete_outline, size: 20)),
          ])),
        )).toList(),
      ))),
      const SizedBox(height: 12),
      QbPrimaryButton(label: 'Review checkout quote', icon: Icons.arrow_forward, enabled: !editing, onPressed: () => context.push('/checkout/address-payment')),
    ],
    TextButton.icon(onPressed: () => context.go('/restaurants'), icon: const Icon(Icons.add), label: const Text('Browse more merchants')),
  ]);
  Map<String, List<Map<String, dynamic>>> _groupedLines() {
    final groups = <String, List<Map<String, dynamic>>>{};
    for (final line in lines) { (groups[line['branch_id'].toString()] ??= []).add(line); }
    return groups;
  }
}

class CheckoutScreen extends ConsumerStatefulWidget {
  const CheckoutScreen({super.key});
  @override ConsumerState<CheckoutScreen> createState() => _CheckoutScreenState();
}
class _CheckoutScreenState extends ConsumerState<CheckoutScreen> {
  bool loading = true, submitting = false; String? error, cartId; Map<String, dynamic>? quote, paymentConfiguration, paymentIntent; List<Map<String, dynamic>> lines = [];
  Razorpay? razorpay;
  @override void initState() {
    super.initState();
    if (!kIsWeb) {
      final gateway = Razorpay();
      razorpay = gateway;
      gateway.on(Razorpay.EVENT_PAYMENT_SUCCESS, _paymentSuccess);
      gateway.on(Razorpay.EVENT_PAYMENT_ERROR, _paymentFailure);
      gateway.on(Razorpay.EVENT_EXTERNAL_WALLET, _externalWallet);
    }
    _quote();
  }
  @override void dispose() { razorpay?.clear(); super.dispose(); }
  Future<void> _quote() async {
    try {
      if (!await _signedIn()) { if (mounted) setState(() { loading = false; error = 'Sign in before checkout.'; }); return; }
      cartId = cartIdStore.value ?? await tokenStore.readValue('qb_cart');
      if (cartId == null) throw Exception('Your cart is empty.');
      final r = await ref.read(transportProvider).post('/api/v1/carts/$cartId/quote');
      Map<String, dynamic>? config;
      try {
        config = Map<String, dynamic>.from((await ref.read(transportProvider).get('/api/v1/payments/configuration')).data);
        // This SDK has no web implementation. Sandbox checkout remains available.
        if (kIsWeb) config['online_payment_available'] = false;
      } catch (_) { config = null; }
      if (mounted) setState(() { quote = Map<String, dynamic>.from(r.data); lines = _items({'items': r.data['lines']}); paymentConfiguration = config; loading = false; error = null; });
    } catch (e) { if (mounted) setState(() { loading = false; error = _message(e); }); }
  }
  Future<void> _confirm() async {
    final q = quote;
    if (q == null || submitting) return;
    final sandboxAvailable = paymentConfiguration?['sandbox_payment_available'] == true;
    final onlineEnabled = paymentConfiguration?['online_payment_available'] == true;
    if (!sandboxAvailable && !onlineEnabled) { _snack(context, 'Online payment is currently unavailable.'); return; }
    setState(() => submitting = true);
    try {
      var key = await tokenStore.readValue('qb_idempotency_${q['id']}');
      key ??= _uuidKey();
      await tokenStore.writeValue('qb_idempotency_${q['id']}', key);
      final response = await ref.read(transportProvider).post('/api/v1/orders/confirm', data: {'quote_id': q['id']}, options: Options(headers: {'Idempotency-Key': key}));
      final orderId = response.data['id'] as String;
      // Confirmation consumes the cart, even when payment still needs recovery.
      await tokenStore.deleteValue('qb_cart');
      cartIdStore.value = null;
      cartCountStore.value = 0;
      if (!mounted) return;
      if (sandboxAvailable) {
        try {
          final api = ref.read(transportProvider);
          final intent = await api.post('/api/v1/finance/sandbox/payment-intents', data: {'order_id': orderId});
          final completed = await api.post('/api/v1/finance/sandbox/payments/${intent.data['id']}/complete');
          if (!mounted) return;
          _snack(context, completed.data['status'] == 'confirmed'
            ? 'Order placed and sandbox payment confirmed. No real money was charged.'
            : 'Order placed. Sandbox payment status: ${completed.data['status']}.');
        } catch (e) {
          if (!mounted) return;
          _snack(context, 'Order placed; sandbox payment did not complete: ${_message(e)}');
        }
      } else if (onlineEnabled) {
        final api = ref.read(transportProvider);
        final paymentKey = 'payment-$key-${DateTime.now().millisecondsSinceEpoch}';
        final payment = await api.post('/api/v1/payments/intents', data: {'order_id': orderId}, options: Options(headers: {'Idempotency-Key': paymentKey}));
        if (!mounted) return;
        setState(() { pendingOrderId = orderId; paymentIntent = Map<String, dynamic>.from(payment.data); submitting = false; });
        if (payment.data['status'] != 'pending') {
          _snack(context, 'Payment status is ${payment.data['status']}. We will not start another charge.');
          context.go('/orders/$orderId/complete');
          return;
        }
        _openRazorpay(payment.data);
        return;
      }
      if (!mounted) return;
      context.go('/orders/$orderId/complete');
    } catch (e) { if (mounted) { setState(() => submitting = false); _snack(context, 'Order was not confirmed: ${_message(e)}. Retry safely with the same checkout.'); } }
  }
  String? pendingOrderId;
  void _openRazorpay(Map<String, dynamic> intent) {
    final gateway = razorpay;
    if (gateway == null) {
      _snack(context, 'Online payment is unavailable in this web build.');
      return;
    }
    gateway.open({'key': intent['key_id'], 'amount': intent['amount_minor'], 'currency': intent['currency'], 'order_id': intent['provider_order_id'], 'name': 'Quickbuddy', 'description': 'Order payment', 'retry': {'enabled': true, 'max_count': 2}});
  }
  Future<void> _paymentSuccess(PaymentSuccessResponse response) async {
    final providerOrderId = response.orderId ?? paymentIntent?['provider_order_id']?.toString();
    final providerPaymentId = response.paymentId;
    final signature = response.signature;
    if (providerOrderId == null || providerPaymentId == null || signature == null) { _snack(context, 'Payment response is incomplete. Check payment status before retrying.'); return; }
    try {
      final result = await ref.read(transportProvider).post('/api/v1/payments/razorpay/verify', data: {'order_id': providerOrderId, 'payment_id': providerPaymentId, 'signature': signature});
      if (!mounted) return;
      if (result.data['status'] == 'confirmed') { context.go('/orders/${pendingOrderId!}/complete'); }
      else { _snack(context, 'Payment status: ${result.data['status']}. We will confirm after provider verification.'); }
    } catch (e) { if (mounted) _snack(context, 'Payment verification is pending. Check order status before retrying: ${_message(e)}'); }
  }
  void _paymentFailure(PaymentFailureResponse response) { if (mounted) _snack(context, 'Payment did not complete. Check order status before trying again.'); }
  void _externalWallet(ExternalWalletResponse response) { if (mounted) _snack(context, 'External wallet selected: ${response.walletName ?? 'wallet'}'); }
  @override Widget build(BuildContext context) => ListView(padding: const EdgeInsets.all(16), children: [
    const _PageHeader(title: 'Review your order', subtitle: 'Each merchant and delivery slot is confirmed separately'),
    if (loading) const Center(child: CircularProgressIndicator()) else if (error != null) _InfoCard(text: error!, action: TextButton(onPressed: _quote, child: const Text('Refresh quote'))) else if (quote != null) ...[
      ..._quoteGroups().entries.map((group) => Card(child: ExpansionTile(
        initiallyExpanded: true,
        title: Text(group.value.first['branch_name']?.toString() ?? 'Merchant delivery', style: const TextStyle(fontWeight: FontWeight.w700)),
        subtitle: Text('${group.value.length} item${group.value.length == 1 ? '' : 's'} · ${group.value.first['delivery_method']} · ${_windowLabel(context, group.value.first['window_starts_at'], group.value.first['window_ends_at'])}'),
        children: [
          ...group.value.map((line) => ListTile(dense: true, contentPadding: const EdgeInsets.symmetric(horizontal: 14), title: Text('${line['product_name']} · ${line['variant_name']}'), subtitle: Text('Qty ${line['quantity']} · ${line['currency']} ${line['unit_price']} each${(line['preparation_notes'] ?? '').toString().isEmpty ? '' : '\n${line['preparation_notes']}'}'), trailing: Text('${line['currency']} ${line['total']}'))),
          _PriceLine('Merchant subtotal', '${group.value.first['currency']} ${group.value.fold<num>(0, (sum, line) => sum + num.parse('${line['total']}')).toStringAsFixed(2)}'),
        ],
      ))),
      const Divider(),
      if (quote!['breakdown'] is Map) _PriceLine('Delivery fee', '${quote!['currency']} ${quote!['breakdown']['delivery']}'),
      _PriceLine('Server quoted total', '${quote!['currency']} ${quote!['total']}', bold: true),
      Text('Quote expires ${quote!['expires_at']}', style: const TextStyle(color: QuickbuddyColors.muted, fontSize: 11)),
      const SizedBox(height: 8),
      Card(child: ListTile(leading: const Icon(Icons.payment_outlined, color: QuickbuddyColors.violet), title: Text(paymentConfiguration?['sandbox_payment_available'] == true ? 'Sandbox payment' : paymentConfiguration?['online_payment_available'] == true ? 'Online payment · Razorpay' : 'Payment unavailable'), subtitle: Text(paymentConfiguration?['sandbox_payment_available'] == true ? 'Test simulation · no real money charged' : paymentConfiguration?['online_payment_available'] == true ? 'Secure checkout. Payment is confirmed by Quickbuddy.' : 'Online payment is currently unavailable.'), trailing: Icon(paymentConfiguration?['sandbox_payment_available'] == true || paymentConfiguration?['online_payment_available'] == true ? Icons.check_circle : Icons.info_outline, color: QuickbuddyColors.violet))),
      const SizedBox(height: 10),
      const QbPreviewNotice(message: 'Separate merchant windows may mean separate deliveries. Only the quoted total is charged; unavailable taxes, fees or discounts are not estimated.'),
      const SizedBox(height: 12),
      QbPrimaryButton(label: submitting ? 'Confirming…' : paymentConfiguration?['sandbox_payment_available'] == true ? 'Place sandbox order' : paymentConfiguration?['online_payment_available'] == true ? 'Place order and pay' : 'Payment unavailable', icon: Icons.lock_outline, enabled: !submitting && (paymentConfiguration?['sandbox_payment_available'] == true || paymentConfiguration?['online_payment_available'] == true), onPressed: submitting || (paymentConfiguration?['sandbox_payment_available'] != true && paymentConfiguration?['online_payment_available'] != true) ? null : _confirm),
    ],
  ]);
  Map<String, List<Map<String, dynamic>>> _quoteGroups() {
    final groups = <String, List<Map<String, dynamic>>>{};
    for (final line in lines) { (groups[line['branch_id'].toString()] ??= []).add(line); }
    return groups;
  }
}

class OrdersScreen extends ConsumerStatefulWidget {
  const OrdersScreen({super.key});
  @override ConsumerState<OrdersScreen> createState() => _OrdersScreenState();
}
class _OrdersScreenState extends ConsumerState<OrdersScreen> {
  bool loading = true; String? error; List<Map<String, dynamic>> orders = [];
  String? viewingItems;
  @override void initState() { super.initState(); _load(); }
  Future<void> _showOrderedItems(String orderId) async {
    if (viewingItems != null) return;
    setState(() => viewingItems = orderId);
    try {
      final api = ref.read(transportProvider);
      final ordered = <Map<String, dynamic>>[];
      String? cursor;
      do {
        final response = await api.get('/api/v1/orders/$orderId/items', queryParameters: {'limit': 100, if (cursor != null) 'cursor': cursor});
        ordered.addAll(_items(response.data));
        cursor = response.data['next_cursor'] as String?;
      } while (cursor != null);
      if (!mounted) return;
      await showModalBottomSheet<void>(context: context, isScrollControlled: true, builder: (ctx) => SafeArea(child: SizedBox(
        height: MediaQuery.sizeOf(ctx).height * .8,
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Padding(padding: const EdgeInsets.all(16), child: Text('Ordered items\n$orderId', style: const TextStyle(fontWeight: FontWeight.w700))),
          const Padding(padding: EdgeInsets.symmetric(horizontal: 16), child: Text('Selections and prices saved with this order.')),
          Expanded(child: ListView(padding: const EdgeInsets.all(16), children: ordered.map((line) => Card(child: Padding(padding: const EdgeInsets.all(12), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('${line['product_name']} · ${line['variant_name']}', style: const TextStyle(fontWeight: FontWeight.w700)),
            Text('Qty ${line['quantity']} ${line['unit']} · ${line['currency']} ${line['unit_price']} each'),
            if ((line['preparation_notes'] ?? '').toString().isNotEmpty) Text('Instructions: ${line['preparation_notes']}'),
            ...(line['addons'] as List? ?? const []).map((extra) => Text('${extra['quantity']} × ${extra['name']} · ${line['currency']} ${extra['unit_price']} each')),
            Text('Line total ${line['currency']} ${line['total']}'),
          ])))).toList())),
        ]),
      )));
    } catch (e) {
      if (mounted) _snack(context, 'Could not load ordered items: ${_message(e)}');
    } finally {
      if (mounted) setState(() => viewingItems = null);
    }
  }
  Future<void> _load() async { if (!await _signedIn()) { if (mounted) setState(() { loading = false; error = 'Sign in to view order history.'; }); return; } try { final r = await ref.read(transportProvider).get('/api/v1/orders?limit=50'); if (mounted) setState(() { orders = _items(r.data); loading = false; error = null; }); } catch (e) { if (mounted) setState(() { loading = false; error = _message(e); }); } }
  Future<void> _reorder(String orderId) async {
    try {
      final api = ref.read(transportProvider);
      final oldLines = (await api.get('/api/v1/orders/$orderId/reorder-lines')).data as List;
      if (oldLines.isEmpty) throw Exception('This order has no reorderable items.');
      String? cartId = cartIdStore.value ?? await tokenStore.readValue('qb_cart');
      if (cartId == null) {
        final created = await api.post('/api/v1/carts');
        cartId = created.data['id'] as String;
        cartIdStore.value = cartId;
        await tokenStore.writeValue('qb_cart', cartId);
      }
      final addressRows = _items((await api.get('/api/v1/addresses?limit=100')).data);
      final savedAddressIds = addressRows.map((a) => a['id'].toString()).toSet();
      final windowsByBranch = <String, List<Map<String, dynamic>>>{};
      var added = 0;
      var skipped = 0;
      for (final raw in oldLines.whereType<Map>()) {
        final line = Map<String, dynamic>.from(raw);
        final branchId = line['branch_id'].toString();
        final method = line['delivery_method'].toString();
        final addressId = line['address_id']?.toString();
        if (method != 'pickup' && (addressId == null || !savedAddressIds.contains(addressId))) { skipped++; continue; }
        final windows = windowsByBranch.putIfAbsent(branchId, () => <Map<String, dynamic>>[]);
        if (windows.isEmpty) windows.addAll(_items((await api.get('/api/v1/merchants/branches/$branchId/windows?limit=30')).data));
        if (windows.isEmpty) { skipped++; continue; }
        await api.post('/api/v1/carts/$cartId/items', data: {
          'branch_id': branchId,
          'variant_id': line['variant_id'],
          'quantity': line['quantity'],
          'address_id': method == 'pickup' ? null : addressId,
          'window_id': windows.first['id'],
          'delivery_method': method,
        });
        added++;
      }
      if (added == 0) throw Exception('No previous items could be added. Check saved delivery addresses and merchant windows.');
      await _refreshCartCount(api);
      if (mounted) { _snack(context, 'Added $added previous item${added == 1 ? '' : 's'} to your cart${skipped > 0 ? ' · $skipped skipped' : ''}. Review current prices and slots before ordering.'); context.push('/cart'); }
    } catch (e) { if (mounted) _snack(context, _message(e)); }
  }
  Future<void> _reviewOrder(String orderId) async {
    try {
      final api = ref.read(transportProvider);
      final items = _items((await api.get('/api/v1/orders/$orderId/reviewable-items?limit=100')).data);
      var submitted = 0;
      for (final item in items.where((row) => row['rating'] == null)) {
        if (!mounted) return;
        final feedback = await _feedbackDialog(context, 'Rate ${item['product_name']}');
        if (feedback == null) continue;
        await api.post('/api/v1/order-items/${item['id']}/review', data: feedback);
        submitted++;
      }
      if (mounted) _snack(context, submitted == 0 ? 'No unrated delivered items.' : 'Thanks for rating $submitted item${submitted == 1 ? '' : 's'}.');
    } catch (e) {
      if (mounted) _snack(context, _message(e));
    }
  }
  Future<void> _reviewPartner(String orderId) async {
    try {
      final api = ref.read(transportProvider);
      final deliveries = _items((await api.get('/api/v1/orders/$orderId/reviewable-deliveries')).data);
      final pending = deliveries.where((r) => r['rating'] == null).toList();
      if (pending.isEmpty && mounted) { _snack(context, 'No unrated completed deliveries.'); }
      for (final delivery in pending) {
        if (!mounted) return;
        final feedback = await _feedbackDialog(context, 'Rate delivery partner');
        if (feedback == null) continue;
        await api.post('/api/v1/deliveries/${delivery['id']}/review', data: feedback);
        if (mounted) _snack(context, 'Thanks for reviewing your delivery partner.');
      }
    } catch (e) { if (mounted) _snack(context, _message(e)); }
  }
  @override Widget build(BuildContext context) => ListView(padding: const EdgeInsets.all(16), children: [
    const _PageHeader(title: 'Your orders', subtitle: 'Order history from your account'),
    if (loading) const Center(child: CircularProgressIndicator())
    else if (error != null) _InfoCard(text: error!, action: TextButton(onPressed: error!.startsWith('Sign in') ? () => context.push('/sign-in').then((_) => _load()) : _load, child: Text(error!.startsWith('Sign in') ? 'Sign in' : 'Retry')))
    else if (orders.isEmpty) const _InfoCard(text: 'No orders yet. Your confirmed orders will appear here.')
    else ...orders.map((o) => Card(child: Column(children: [
      ListTile(leading: const Icon(Icons.receipt_long, color: QuickbuddyColors.violet), title: Text('Order ${o['id']}'), subtitle: Text('${o['status']} · ${o['currency']} ${o['total']}'), trailing: const Icon(Icons.chevron_right), onTap: () => context.push('/orders/${o['id']}/tracking')),
      Align(alignment: Alignment.centerRight, child: TextButton.icon(onPressed: viewingItems == null ? () => _showOrderedItems(o['id'].toString()) : null, icon: const Icon(Icons.receipt_long_outlined), label: Text(viewingItems == o['id'] ? 'Loading items…' : 'View ordered items'))),
      if (o['status'] == 'completed') Align(alignment: Alignment.centerRight, child: TextButton.icon(onPressed: () => _reviewPartner(o['id'].toString()), icon: const Icon(Icons.delivery_dining), label: const Text('Rate delivery partner'))),
      if (o['status'] == 'completed') Align(alignment: Alignment.centerRight, child: TextButton.icon(onPressed: () => _reviewOrder(o['id'].toString()), icon: const Icon(Icons.star_outline, size: 17), label: const Text('Review food & restaurant'))),
      Align(alignment: Alignment.centerRight, child: TextButton.icon(onPressed: () => _reorder(o['id'].toString()), icon: const Icon(Icons.replay, size: 17), label: const Text('Add items again'))),
    ]))),
  ]);
}

class TrackingScreen extends ConsumerStatefulWidget {
  const TrackingScreen({super.key, required this.orderId}); final String orderId;
  @override ConsumerState<TrackingScreen> createState() => _TrackingScreenState();
}
class _TrackingScreenState extends ConsumerState<TrackingScreen> with WidgetsBindingObserver {
  String? acknowledging;
  Future<void> _acknowledge(Map delivery) async {
    if (acknowledging != null || error != null) return;
    final requestedOrder = widget.orderId;
    final received = await showDialog<bool>(context: context, builder: (ctx) => AlertDialog(
      title: const Text('Confirm receipt'),
      content: const Text('Confirm only after you have received this order. This records your authenticated recipient acknowledgment.'),
      actions: [TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Not yet')),
        FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('I received this order'))],
    ));
    if (received != true || !mounted || widget.orderId != requestedOrder) return;
    setState(() => acknowledging = '${delivery['delivery_id']}');
    try {
      await ref.read(transportProvider).post('/api/v1/delivery-tasks/${delivery['delivery_id']}/acknowledge',
        data: {'expected_version': delivery['version']});
      await _load();
      if (mounted) _snack(context, 'Receipt confirmed. Delivery status has been refreshed.');
    } catch (e) { if (mounted) _snack(context, _message(e)); await _load(); }
    finally { if (mounted) setState(() => acknowledging = null); }
  }
  bool foreground = true;
  @override void didChangeAppLifecycleState(AppLifecycleState state) { foreground = state == AppLifecycleState.resumed; if (foreground) _load(); }
  Timer? timer; bool loading = true, polling = false; String? error; Map<String, dynamic>? tracking;
  int trackingGeneration = 0;
  @override void initState() { super.initState(); WidgetsBinding.instance.addObserver(this); _load(); timer = Timer.periodic(const Duration(seconds: 5), (_) { if (foreground) _load(); }); }
  @override void didUpdateWidget(covariant TrackingScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.orderId != widget.orderId) {
      trackingGeneration++;
      tracking = null; error = null; acknowledging = null; loading = true; polling = false;
      _load();
    }
  }
  @override void dispose() { timer?.cancel(); WidgetsBinding.instance.removeObserver(this); super.dispose(); }
  Future<void> _load() async {
    if (polling) return;
    final generation = trackingGeneration;
    polling = true;
    try {
      final r = await ref.read(transportProvider).get('/api/v1/orders/${widget.orderId}/tracking');
      if (mounted && generation == trackingGeneration) setState(() { tracking = Map<String, dynamic>.from(r.data); loading = false; error = null; });
    } catch (e) { if (mounted && generation == trackingGeneration) setState(() {
      if (e is DioException && const {401, 403, 404}.contains(e.response?.statusCode)) tracking = null;
      loading = false; error = _message(e);
    }); }
    finally { if (generation == trackingGeneration) polling = false; }
  }
  @override Widget build(BuildContext context) => ListView(padding: const EdgeInsets.all(16), children: [
    _PageHeader(title: 'Order tracking', subtitle: 'Each merchant delivery updates separately', action: TextButton(onPressed: () => context.go('/account'), child: const Text('Help'))),
    if (loading) const Center(child: CircularProgressIndicator()) else if (error != null) _InfoCard(text: error!, action: TextButton(onPressed: _load, child: const Text('Reconnect'))),
    if (tracking != null) ...[
      if (error != null) const QbStatusChip('Showing last known snapshot', tone: 'warning'),
      if (tracking!['deliveries'] is List) ...(tracking!['deliveries'] as List).whereType<Map>().map((d) => Card(child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [if (d['pilot_location'] is Map) DeliveryPartnerMap(location: Map<String, dynamic>.from(d['pilot_location'])), ListTile(leading: const Icon(Icons.local_shipping_outlined, color: QuickbuddyColors.violet), title: Text('Delivery · ${d['status']}'), subtitle: Text('Restaurant: ${d['merchant_status'] ?? 'unavailable'} · ${d['delivery_method']}${d['pilot_location'] == null ? ' · Location unavailable' : ' · ${d['pilot_location']['source'] == 'test_injected' ? 'Synthetic GPS' : 'Device GPS'} ${d['pilot_location']['latitude']}, ${d['pilot_location']['longitude']} · Updated ${d['pilot_location']['observed_at']}'}')), if (d['status'] == 'picked_up' || (d['delivery_method'] == 'pickup' && d['merchant_status'] == 'ready' && d['status'] == 'unassigned')) Padding(padding: const EdgeInsets.all(12), child: FilledButton.icon(onPressed: acknowledging != null || error != null ? null : () => _acknowledge(d), icon: const Icon(Icons.verified_outlined), label: Text(acknowledging == d['delivery_id'] ? 'Confirming receipt…' : 'Confirm order received'))), if (const {'assigned', 'picked_up'}.contains(d['status'])) Padding(padding: const EdgeInsets.fromLTRB(12, 0, 12, 12), child: DeliveryCallButton(controller: deliveryCalls, deliveryId: '${d['delivery_id']}', label: 'Call delivery partner'))]))),
      Text('Snapshot refreshed ${tracking!['generated_at'] ?? ''}', style: const TextStyle(fontSize: 10, color: QuickbuddyColors.muted)),
      const SizedBox(height: 6),
      const QbPreviewNotice(message: 'Live location refreshes every 5 seconds while this screen is open. Only fresh, consented partner positions are shown. No route or ETA is estimated.'),
    ],
  ]);
}


class OrderScreen extends ConsumerStatefulWidget {
  const OrderScreen({super.key, required this.orderId}); final String orderId;
  @override ConsumerState<OrderScreen> createState() => _OrderScreenState();
}
class _OrderScreenState extends ConsumerState<OrderScreen> {
  bool loading = true, paymentBusy = false; String? error; Map<String, dynamic>? order, payment;
  @override void initState() { super.initState(); _load(); }
  Future<void> _load() async {
    try {
      final api = ref.read(transportProvider);
      final result = await api.get('/api/v1/orders/${widget.orderId}');
      Map<String, dynamic>? currentPayment;
      try { currentPayment = Map<String, dynamic>.from((await api.get('/api/v1/orders/${widget.orderId}/payment')).data); }
      on DioException catch (e) { if (e.response?.statusCode != 404) rethrow; }
      if (mounted) setState(() { order = Map<String, dynamic>.from(result.data); payment = currentPayment; loading = false; error = null; });
    } catch (e) { if (mounted) setState(() { loading = false; error = _message(e); }); }
  }
  Future<void> _resumeSandboxPayment() async {
    if (!sandboxEnabled || paymentBusy) return;
    setState(() => paymentBusy = true);
    try {
      final api = ref.read(transportProvider);
      final intent = await api.post('/api/v1/finance/sandbox/payment-intents', data: {'order_id': widget.orderId});
      final response = await api.post('/api/v1/finance/sandbox/payments/${intent.data['id']}/complete');
      if (mounted) { setState(() => payment = Map<String, dynamic>.from(response.data)); _snack(context, 'Sandbox payment status: ${response.data['status']}. No real money was charged.'); }
    } catch (e) { if (mounted) _snack(context, 'Payment is still pending: ${_message(e)}'); }
    finally { if (mounted) setState(() => paymentBusy = false); }
  }
  Future<void> _refreshPaymentStatus() async {
    final current = payment;
    if (current == null || paymentBusy) return;
    setState(() => paymentBusy = true);
    try {
      final response = await ref.read(transportProvider).get('/api/v1/payments/${current['id']}');
      if (mounted) { setState(() => payment = Map<String, dynamic>.from(response.data)); _snack(context, 'Verified payment status: ${response.data['status']}.'); }
    } catch (e) { if (mounted) _snack(context, 'Payment status could not be refreshed: ${_message(e)}'); }
    finally { if (mounted) setState(() => paymentBusy = false); }
  }
  @override Widget build(BuildContext context) => ListView(padding: const EdgeInsets.all(16), children: [
    const Icon(Icons.check_circle_outline, color: QuickbuddyColors.green, size: 58),
    const _PageHeader(title: 'Order received', subtitle: 'Order confirmation is loaded from Quickbuddy'),
    if (loading) const Center(child: CircularProgressIndicator()) else if (error != null) _InfoCard(text: error!, action: TextButton(onPressed: _load, child: const Text('Retry'))) else if (order != null) ...[
      Text('Order ${widget.orderId}', textAlign: TextAlign.center, style: const TextStyle(fontWeight: FontWeight.w700)),
      const SizedBox(height: 5), Text('Status: ${order!['status']} · ${order!['currency']} ${order!['total']}', textAlign: TextAlign.center),
      const SizedBox(height: 12),
      Card(child: ListTile(leading: Icon(payment?['status'] == 'confirmed' ? Icons.check_circle : Icons.pending_outlined, color: payment?['status'] == 'confirmed' ? QuickbuddyColors.green : QuickbuddyColors.amber), title: Text('Payment ${payment?['status'] ?? 'not started'}'), subtitle: Text(payment == null ? 'No payment has been started.' : '${payment!['provider']} · ${payment!['currency']} ${payment!['amount']}'))),
      if (payment != null && payment?['status'] != 'confirmed') OutlinedButton.icon(onPressed: paymentBusy ? null : payment?['provider'] == 'sandbox' ? _resumeSandboxPayment : _refreshPaymentStatus, icon: const Icon(Icons.refresh), label: Text(paymentBusy ? 'Checking…' : payment?['provider'] == 'sandbox' ? 'Continue sandbox payment' : 'Check payment status')),
      QbPrimaryButton(label: 'Track order', onPressed: () => context.push('/orders/${widget.orderId}/tracking')),
      if (payment?['provider'] == 'sandbox') const QbPreviewNotice(message: 'Sandbox payment has no real-money effect. You can rate delivered items from your order history.'),
    ],
  ]);
}

class AccountScreen extends ConsumerStatefulWidget {
  const AccountScreen({super.key});
  @override ConsumerState<AccountScreen> createState() => _AccountScreenState();
}
class _AccountScreenState extends ConsumerState<AccountScreen> {
  bool loading = true, signedIn = false; String? error; List<Map<String, dynamic>> addresses = [], tickets = [];
  @override void initState() { super.initState(); _load(); }
  Future<void> _load() async { signedIn = await _signedIn(); if (!signedIn) { if (mounted) setState(() { loading = false; }); return; } try { final api = ref.read(transportProvider); final results = await Future.wait([api.get('/api/v1/addresses?limit=50'), api.get('/api/v1/me/support/tickets?limit=50')]); if (mounted) setState(() { addresses = _items(results[0].data); tickets = _items(results[1].data); loading = false; error = null; }); } catch (e) { if (mounted) setState(() { loading = false; error = _message(e); }); } }
  Future<void> _signOut() async {
    await deliveryCalls.hangUp();
    await customerPush.signOut();
    try {
      final refresh = await tokenStore.refreshToken();
      if (refresh != null) await ref.read(transportProvider).post('/api/v1/auth/logout', data: {'refresh_token': refresh});
    } catch (_) {
      // Local credentials are always cleared even if revocation cannot reach the server.
    }
    await tokenStore.clear(); await tokenStore.deleteValue('qb_cart'); cartIdStore.value = null; cartCountStore.value = 0;
    if (mounted) setState(() { signedIn = false; addresses = []; tickets = []; });
  }
  @override Widget build(BuildContext context) => ListView(padding: const EdgeInsets.all(16), children: [const _PageHeader(title: 'Account', subtitle: 'Profile, addresses and help'), if (loading) const Center(child: CircularProgressIndicator()) else if (!signedIn) ...[const _InfoCard(text: 'Sign in with email and password to access your account.'), QbPrimaryButton(label: 'Sign in / create account', onPressed: () async { await context.push('/sign-in'); _load(); })] else ...[
    const ListTile(leading: CircleAvatar(child: Icon(Icons.person)), title: Text('Quickbuddy customer'), subtitle: Text('Authenticated account')),
    const QbSectionTitle('Saved addresses'),
    OutlinedButton.icon(onPressed: () => _addAddress(context), icon: const Icon(Icons.add_location_alt_outlined), label: const Text('Add address')),
    if (error != null) _InfoCard(text: error!) else if (addresses.isEmpty) const _InfoCard(text: 'No saved addresses. Address entry requires city, address text and coordinates; map/geocoding is not configured.'),
    ...addresses.map((a) => ListTile(leading: const Icon(Icons.location_on_outlined), title: Text('${a['label']}'), subtitle: Text('${a['address_text']}'))),
    const QbPreviewNotice(message: 'Address creation requires coordinates. Choose a city and enter a verified latitude/longitude when backend location setup is available.'),
    const SizedBox(height: 12),
    const QbSectionTitle('Customer services'),
    ListTile(leading: const Icon(Icons.support_agent), title: const Text('Contact support'), onTap: () => _createTicket(context)),
    if (tickets.isEmpty) const ListTile(leading: Icon(Icons.inbox_outlined), title: Text('My support requests'), subtitle: Text('Your requests and replies will appear here.')) else ...[
      const QbSectionTitle('My support requests'),
      ...tickets.map((ticket) => ListTile(leading: const Icon(Icons.chat_bubble_outline), title: Text(ticket['subject']?.toString() ?? 'Support request'), subtitle: Text('Status: ${ticket['status']}'), trailing: const Icon(Icons.chevron_right), onTap: () => _showTicket(ticket))),
    ],
    ListTile(leading: const Icon(Icons.notifications_outlined), title: const Text('Notifications'), subtitle: const Text('Offers, greetings and order updates'), trailing: const Icon(Icons.chevron_right), onTap: () => context.push('/notifications')),
    const ListTile(leading: Icon(Icons.star_border), title: Text('Ratings and reviews'), subtitle: Text('Rate delivered items from completed orders')),
    const ListTile(leading: Icon(Icons.favorite_border), title: Text('Favorites'), subtitle: Text('Favorites API is not configured')),
    OutlinedButton.icon(onPressed: _signOut, icon: const Icon(Icons.logout), label: const Text('Sign out')),
  ]]);
  Future<void> _createTicket(BuildContext context) async {
    final subject = TextEditingController();
    final message = TextEditingController();
    final ok = await showDialog<bool>(context: context, builder: (ctx) => AlertDialog(title: const Text('Contact support'), content: Column(mainAxisSize: MainAxisSize.min, children: [TextField(controller: subject, decoration: const InputDecoration(labelText: 'Subject')), TextField(controller: message, decoration: const InputDecoration(labelText: 'How can we help?'))]), actions: [TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')), FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Create ticket'))]));
    if (ok == true) {
      try {
        final api = ref.read(transportProvider);
        final created = await api.post('/api/v1/support/tickets', data: {'subject': subject.text.trim()});
        if (message.text.trim().isNotEmpty) {
          await api.post('/api/v1/support/tickets/${created.data['id']}/messages', data: {'body': message.text.trim()});
        }
        if (context.mounted) _snack(context, 'Support ticket created.');
        await _load();
      } catch (e) { if (context.mounted) _snack(context, _message(e)); }
    }
    subject.dispose(); message.dispose();
  }
  Future<void> _showTicket(Map<String, dynamic> ticket) async {
    try {
      final result = await ref.read(transportProvider).get(
        '/api/v1/me/support/tickets/${ticket['id']}/messages?limit=50',
      );
      final messages = _items(result.data);
      if (!mounted) return;
      await showDialog<void>(context: context, builder: (context) => AlertDialog(
        title: Text(ticket['subject']?.toString() ?? 'Support request'),
        content: SizedBox(width: 420, height: 360, child: messages.isEmpty
          ? const Text('No replies yet. Your support team will respond here.')
          : ListView(shrinkWrap: true, children: messages.map((message) => ListTile(
              contentPadding: EdgeInsets.zero,
              title: Text(message['author'] == 'you' ? 'You' : 'Quickbuddy support', style: const TextStyle(fontWeight: FontWeight.w700)),
              subtitle: Text(message['body']?.toString() ?? ''),
            )).toList())),
        actions: [TextButton(onPressed: () => Navigator.pop(context), child: const Text('Close'))],
      ));
    } catch (e) {
      if (mounted) _snack(context, _message(e));
    }
  }
  Future<void> _addAddress(BuildContext context) async {
    final dio = ref.read(transportProvider);
    try {
      final cities = _items((await dio.get('/api/v1/geo/cities?limit=100')).data);
      if (!context.mounted) return;
      if (cities.isEmpty) { if (context.mounted) _snack(context, 'No active cities are configured.'); return; }
      final label = TextEditingController();
      final text = TextEditingController();
      final latitude = TextEditingController();
      final longitude = TextEditingController();
      String cityId = cities.first['id'] as String;
      final saved = await showDialog<bool>(context: context, builder: (ctx) => StatefulBuilder(builder: (ctx, update) => AlertDialog(
        title: const Text('Add delivery address'),
        content: SingleChildScrollView(child: Column(mainAxisSize: MainAxisSize.min, children: [
          DropdownButtonFormField<String>(value: cityId, decoration: const InputDecoration(labelText: 'City'), items: cities.map((c) => DropdownMenuItem(value: c['id'] as String, child: Text('${c['name']}'))).toList(), onChanged: (v) => update(() => cityId = v!)),
          TextField(controller: label, decoration: const InputDecoration(labelText: 'Label (Home, Work…)')),
          TextField(controller: text, maxLines: 2, decoration: const InputDecoration(labelText: 'Full address')),
          TextField(controller: latitude, keyboardType: const TextInputType.numberWithOptions(decimal: true, signed: true), decoration: const InputDecoration(labelText: 'Latitude')),
          TextField(controller: longitude, keyboardType: const TextInputType.numberWithOptions(decimal: true, signed: true), decoration: const InputDecoration(labelText: 'Longitude')),
        ])),
        actions: [TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')), FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Save'))],
      )));
      if (saved == true) {
        await dio.post('/api/v1/addresses', data: {'city_id': cityId, 'label': label.text.trim(), 'address_text': text.text.trim(), 'latitude': latitude.text.trim(), 'longitude': longitude.text.trim()});
        if (context.mounted) _snack(context, 'Address saved. The backend will verify serviceability at checkout.');
        await _load();
      }
      label.dispose(); text.dispose(); latitude.dispose(); longitude.dispose();
    } catch (e) { if (context.mounted) _snack(context, _message(e)); }
  }
}

class SignInScreen extends ConsumerStatefulWidget {
  const SignInScreen({super.key});
  @override ConsumerState<SignInScreen> createState() => _SignInScreenState();
}
class _SignInScreenState extends ConsumerState<SignInScreen> {
  final formKey = GlobalKey<FormState>();
  final email = TextEditingController(), password = TextEditingController(); bool create = false, busy = false;
  @override void dispose() { email.dispose(); password.dispose(); super.dispose(); }
  Future<void> _submit() async {
    if (!(formKey.currentState?.validate() ?? false)) return;
    setState(() => busy = true);
    try {
      final dio = ref.read(transportProvider);
      if (create) {
        await dio.post('/api/v1/auth/register', data: {'email': email.text.trim(), 'password': password.text});
      }
      final response = await dio.post('/api/v1/auth/login', data: {'email': email.text.trim(), 'password': password.text});
      await tokenStore.saveTokens(response.data['access_token'] as String, response.data['refresh_token'] as String);
      unawaited(customerPush.enable());
      if (mounted) { context.pop(); }
    } catch (e) { if (mounted) _snack(context, _message(e)); }
    finally { if (mounted) setState(() => busy = false); }
  }
  @override Widget build(BuildContext context) => ListView(padding: const EdgeInsets.all(22), children: [
    const SizedBox(height: 14), const Center(child: QbBrand()), const SizedBox(height: 24),
    Text(create ? 'Create your account' : 'Welcome back', style: const TextStyle(fontSize: 23, fontWeight: FontWeight.w800)),
    const SizedBox(height: 8), const Text('Sign in to save your address, cart and orders.', style: TextStyle(color: QuickbuddyColors.muted)),
    const SizedBox(height: 14), const QbPreviewNotice(message: 'Email/password is supported. Phone OTP registration and recovery are not implemented.'),
    const SizedBox(height: 12),
    Form(key: formKey, child: Column(children: [
      TextFormField(controller: email, keyboardType: TextInputType.emailAddress, autofillHints: const [AutofillHints.email], textInputAction: TextInputAction.next, validator: (v) => v == null || !RegExp(r'^[^\s@]+@[^\s@]+\.[^\s@]+$').hasMatch(v.trim()) ? 'Enter a valid email address.' : null, decoration: const InputDecoration(labelText: 'Email', prefixIcon: Icon(Icons.mail_outline))),
      const SizedBox(height: 10),
      TextFormField(controller: password, obscureText: true, autofillHints: [create ? AutofillHints.newPassword : AutofillHints.password], textInputAction: TextInputAction.done, onFieldSubmitted: (_) => _submit(), validator: (v) => v == null || (create ? v.length < 12 : v.isEmpty) ? (create ? 'Use at least 12 characters.' : 'Enter your password.') : null, decoration: InputDecoration(labelText: 'Password', helperText: create ? 'Use at least 12 characters.' : null, prefixIcon: const Icon(Icons.lock_outline))),
    ])),
    const SizedBox(height: 14), QbPrimaryButton(label: busy ? 'Please wait…' : create ? 'Create account' : 'Sign in', enabled: !busy, onPressed: busy ? null : _submit),
    TextButton(onPressed: busy ? null : () => setState(() { create = !create; formKey.currentState?.reset(); }), child: Text(create ? 'Already registered? Sign in' : 'New to Quickbuddy? Create account')),
  ]);
}

class OnboardingScreen extends StatelessWidget {
  const OnboardingScreen({super.key});
  @override Widget build(BuildContext context) => ListView(padding: const EdgeInsets.fromLTRB(20, 16, 20, 24), children: [
    Row(children: [const QbBrand(), const Spacer(), TextButton(onPressed: () => context.go('/'), child: const Text('Skip'))]),
    const SizedBox(height: 14),
    ClipRRect(borderRadius: BorderRadius.circular(21), child: Stack(alignment: Alignment.bottomLeft, children: [const QbPhoto('burger', width: double.infinity, height: 390, radius: 0), Container(height: 78, color: const Color(0xCC1B1747)), const Padding(padding: EdgeInsets.all(18), child: Text('Good food.\nBrighter days.', style: TextStyle(color: Colors.white, fontSize: 25, height: 1.1, fontWeight: FontWeight.w800)))])),
    const SizedBox(height: 18),
    const Text('Everything you need, delivered happier.', textAlign: TextAlign.center, style: TextStyle(fontSize: 20, fontWeight: FontWeight.w800, color: QuickbuddyColors.indigo)),
    const SizedBox(height: 7),
    const Text('Food, groceries, medicines and essentials — discover local merchants around you.', textAlign: TextAlign.center, style: TextStyle(color: QuickbuddyColors.muted, fontSize: 12, height: 1.5)),
    const SizedBox(height: 18),
    QbPrimaryButton(label: 'Get started', onPressed: () => context.go('/')),
    TextButton(onPressed: () => context.push('/sign-in'), child: const Text('Sign in or create account')),
  ]);
}

class _PageHeader extends StatelessWidget { const _PageHeader({required this.title, required this.subtitle, this.action}); final String title, subtitle; final Widget? action; @override Widget build(BuildContext context) => Padding(padding: const EdgeInsets.only(bottom: 14), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [Row(children: [Expanded(child: Text(title, style: const TextStyle(fontSize: 21, fontWeight: FontWeight.w800, color: QuickbuddyColors.ink))), if (action != null) action!]), const SizedBox(height: 4), Text(subtitle, style: const TextStyle(fontSize: 12, color: QuickbuddyColors.muted))])); }
class _InfoCard extends StatelessWidget { const _InfoCard({required this.text, this.action}); final String text; final Widget? action; @override Widget build(BuildContext context) => QbPanel(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [Text(text, style: const TextStyle(fontSize: 12, height: 1.45)), if (action != null) Align(alignment: Alignment.centerRight, child: action!)])); }
class _PriceLine extends StatelessWidget { const _PriceLine(this.label, this.value, {this.bold = false}); final String label, value; final bool bold; @override Widget build(BuildContext context) => Padding(padding: const EdgeInsets.symmetric(vertical: 8), child: Row(children: [Expanded(child: Text(label, style: TextStyle(fontWeight: bold ? FontWeight.w700 : FontWeight.normal))), Text(value, style: TextStyle(fontWeight: bold ? FontWeight.w800 : FontWeight.w600))])); }


Future<Map<String, dynamic>?> _feedbackDialog(BuildContext context, String title) async {
  var rating = 0;
  var comment = '';
  return showDialog<Map<String, dynamic>>(context: context, builder: (dialogContext) => StatefulBuilder(
    builder: (dialogContext, update) => AlertDialog(
      title: Text(title),
      content: SizedBox(width: 320, child: SingleChildScrollView(child: Column(mainAxisSize: MainAxisSize.min, children: [
        Wrap(children: List.generate(5, (index) => IconButton(
          tooltip: '${index + 1} stars', onPressed: () => update(() => rating = index + 1),
          icon: Icon(index < rating ? Icons.star : Icons.star_border, color: QuickbuddyColors.orange)))),
        TextField(maxLength: 2000, maxLines: 3, onChanged: (value) => comment = value,
          decoration: const InputDecoration(labelText: 'Review comment (optional)', hintText: 'Tell us about your experience')),
        const Text('Only completed purchases can be reviewed.'),
      ]))),
      actions: [TextButton(onPressed: () => Navigator.pop(dialogContext), child: const Text('Skip')),
        FilledButton(onPressed: rating == 0 ? null : () => Navigator.pop(dialogContext, {'rating': rating, 'body': comment.trim()}), child: const Text('Submit'))],
    )));
}

class RestaurantReviewsScreen extends ConsumerStatefulWidget {
  const RestaurantReviewsScreen({super.key, required this.branchId});
  final String branchId;
  @override ConsumerState<RestaurantReviewsScreen> createState() => _RestaurantReviewsScreenState();
}
class _RestaurantReviewsScreenState extends ConsumerState<RestaurantReviewsScreen> {
  List<Map<String, dynamic>> reviews = [];
  String? error, nextCursor;
  dynamic average;
  int count = 0;
  bool busy = false;
  @override void initState() { super.initState(); _load(); }
  Future<void> _load({bool more = false}) async {
    if (busy) return;
    setState(() { busy = true; error = null; });
    try {
      final response = await ref.read(transportProvider).get('/api/v1/merchants/branches/${widget.branchId}/reviews', queryParameters: {if (more && nextCursor != null) 'cursor': nextCursor});
      if (mounted) setState(() { reviews = more ? [...reviews, ..._items(response.data)] : _items(response.data); average = response.data['average_rating']; count = response.data['review_count'] as int; nextCursor = response.data['next_cursor'] as String?; });
    } catch (e) { if (mounted) setState(() => error = _message(e)); }
    finally { if (mounted) setState(() => busy = false); }
  }
  @override Widget build(BuildContext context) => Scaffold(appBar: AppBar(title: const Text('Restaurant reviews')),
    body: RefreshIndicator(onRefresh: _load, child: ListView(padding: const EdgeInsets.all(16), physics: const AlwaysScrollableScrollPhysics(), children: [
      Text(average == null ? 'No ratings yet' : '${num.parse('$average').toStringAsFixed(1)} / 5 · $count reviews', style: Theme.of(context).textTheme.headlineSmall),
      const Text('Ratings and comments from customers who ordered and received these items.'),
      if (error != null) _InfoCard(text: error!, action: TextButton(onPressed: _load, child: const Text('Retry'))),
      if (!busy && error == null && reviews.isEmpty) const _InfoCard(text: 'Be the first to review after your food is delivered.'),
      for (final review in reviews) Card(child: ListTile(
        title: Text('${review['rating']} ★ · ${review['product_name']}'),
        subtitle: Text('Verified purchase · ${review['created_at']}\n${review['body'] ?? ''}'), isThreeLine: true)),
      if (busy) const Center(child: CircularProgressIndicator()),
      if (!busy && nextCursor != null) TextButton(onPressed: () => _load(more: true), child: const Text('Load more reviews')),
    ])));
}

class NotificationsScreen extends ConsumerStatefulWidget {
  const NotificationsScreen({super.key, this.initialCategory});
  final String? initialCategory;
  @override ConsumerState<NotificationsScreen> createState() => _NotificationsScreenState();
}
class _NotificationsScreenState extends ConsumerState<NotificationsScreen> with WidgetsBindingObserver {
  Timer? timer;
  bool busy = false;
  String? category, error, nextCursor;
  List<Map<String, dynamic>> rows = [];
  Map<String, dynamic> unread = {};
  static const categories = {'offers': 'Offers', 'greetings': 'Greetings', 'transactional': 'Transactional'};
  @override void initState() { super.initState(); category = categories.containsKey(widget.initialCategory) ? widget.initialCategory : null; WidgetsBinding.instance.addObserver(this); _load(); _start(); }
  @override void didUpdateWidget(covariant NotificationsScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.initialCategory != widget.initialCategory) {
      category = categories.containsKey(widget.initialCategory) ? widget.initialCategory : null;
      rows = []; nextCursor = null;
      _load();
    }
  }
  void _start() { timer?.cancel(); timer = Timer.periodic(const Duration(seconds: 5), (_) => _load()); }
  @override void didChangeAppLifecycleState(AppLifecycleState state) { if (state == AppLifecycleState.resumed) { _load(); _start(); } else { timer?.cancel(); } }
  @override void dispose() { timer?.cancel(); WidgetsBinding.instance.removeObserver(this); super.dispose(); }
  Future<void> _load({bool more = false}) async {
    if (busy) return;
    final selected = category;
    setState(() => busy = true);
    try {
      final response = await ref.read(transportProvider).get('/api/v1/notifications', queryParameters: {if (selected != null) 'category': selected, if (more && nextCursor != null) 'cursor': nextCursor});
      if (mounted && selected == category) setState(() {
        final loaded = _items(response.data);
        rows = more ? [...rows, ...loaded] : loaded;
        unread = Map<String, dynamic>.from(response.data['unread_counts'] as Map);
        nextCursor = response.data['next_cursor'] as String?;
        error = null;
      });
    } catch (e) { if (mounted) setState(() => error = _message(e)); }
    finally { if (mounted) setState(() => busy = false); }
  }
  Future<void> _read(Map<String, dynamic> row) async {
    try { await ref.read(transportProvider).post('/api/v1/notifications/${row['id']}/read'); await _load(); }
    catch (e) { if (mounted) _snack(context, _message(e)); }
  }
  @override Widget build(BuildContext context) => RefreshIndicator(onRefresh: _load,
    child: ListView(padding: const EdgeInsets.all(16), physics: const AlwaysScrollableScrollPhysics(), children: [
      const _PageHeader(title: 'Notifications', subtitle: 'Refreshes every 5 seconds while open'),
      ValueListenableBuilder<String>(valueListenable: customerPush.status, builder: (context, value, _) => ListTile(
        leading: const Icon(Icons.notifications_active_outlined), title: Text(value),
        subtitle: const Text('Receive alerts when Quickbuddy is closed.'),
        trailing: TextButton(onPressed: customerPush.enable, child: const Text('Enable notifications')))),
      Wrap(spacing: 8, children: [
        ChoiceChip(label: const Text('All'), selected: category == null, onSelected: busy ? null : (_) { setState(() { category = null; rows = []; nextCursor = null; }); _load(); }),
        for (final entry in categories.entries) ChoiceChip(label: Text('${entry.value} (${unread[entry.key] ?? 0})'), selected: category == entry.key,
          onSelected: busy ? null : (_) { setState(() { category = entry.key; rows = []; nextCursor = null; }); _load(); }),
      ]),
      if (error != null) _InfoCard(text: error!, action: TextButton(onPressed: _load, child: const Text('Retry'))),
      if (!busy && error == null && rows.isEmpty) const _InfoCard(text: 'You are all caught up. New notifications will appear here.'),
      for (final row in rows) Card(child: ListTile(
        leading: Icon(row['category'] == 'offers' ? Icons.local_offer_outlined : row['category'] == 'greetings' ? Icons.celebration_outlined : Icons.receipt_long_outlined, color: row['read_at'] == null ? QuickbuddyColors.orange : null),
        title: Text('${row['title']}', style: TextStyle(fontWeight: row['read_at'] == null ? FontWeight.bold : FontWeight.normal)),
        subtitle: Text('${row['body']}\n${row['created_at']}'),
        trailing: row['read_at'] == null ? const Icon(Icons.circle, size: 8, color: QuickbuddyColors.orange) : const Icon(Icons.done, size: 16),
        onTap: row['read_at'] == null ? () => _read(row) : null,
      )),
      if (busy) const Center(child: CircularProgressIndicator()),
      if (!busy && nextCursor != null) TextButton(onPressed: () => _load(more: true), child: const Text('Older notifications')),
    ]));
}
