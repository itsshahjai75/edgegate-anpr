import 'package:flutter/material.dart';
import '../models/anpr_models.dart';
import '../services/api_service.dart';

class VehiclesScreen extends StatefulWidget {
  final ApiService api;
  final int syncRevision;

  const VehiclesScreen({super.key, required this.api, this.syncRevision = 0});

  @override
  State<VehiclesScreen> createState() => _VehiclesScreenState();
}

class _VehiclesScreenState extends State<VehiclesScreen> {
  final _searchCtrl = TextEditingController();
  List<VehicleModel> _vehicles = [];
  bool _loading = true;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void didUpdateWidget(covariant VehiclesScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.syncRevision != widget.syncRevision) {
      _load();
    }
  }

  @override
  void dispose() {
    _searchCtrl.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    setState(() => _loading = true);
    try {
      final list = await widget.api.listVehicles(search: _searchCtrl.text.trim());
      if (mounted) setState(() => _vehicles = list);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _showVehicleDialog([VehicleModel? existing]) async {
    final plateCtrl = TextEditingController(text: existing?.plateNumber ?? '');
    final ownerCtrl = TextEditingController(text: existing?.ownerName ?? '');
    final compCtrl = TextEditingController(text: existing?.companyName ?? '');
    String vType = existing?.vehicleType ?? 'Car';

    final saved = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(existing == null ? 'Add Authorized Vehicle' : 'Edit Vehicle'),
        content: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              TextField(
                controller: plateCtrl,
                textCapitalization: TextCapitalization.characters,
                decoration: const InputDecoration(labelText: 'Plate Number (e.g. MH12AB1234)'),
              ),
              const SizedBox(height: 10),
              TextField(
                controller: ownerCtrl,
                decoration: const InputDecoration(labelText: 'Owner Name'),
              ),
              const SizedBox(height: 10),
              TextField(
                controller: compCtrl,
                decoration: const InputDecoration(labelText: 'Company (Optional)'),
              ),
              const SizedBox(height: 10),
              DropdownButtonFormField<String>(
                initialValue: vType,
                decoration: const InputDecoration(labelText: 'Vehicle Type'),
                items: const ['Car', 'SUV', 'Truck', 'Van', 'Two-Wheeler']
                    .map((t) => DropdownMenuItem(value: t, child: Text(t)))
                    .toList(),
                onChanged: (v) {
                  if (v != null) vType = v;
                },
              ),
            ],
          ),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(
            onPressed: () async {
              if (existing == null) {
                await widget.api.createVehicle(
                  plateNumber: plateCtrl.text,
                  ownerName: ownerCtrl.text,
                  companyName: compCtrl.text.isEmpty ? null : compCtrl.text,
                  vehicleType: vType,
                );
              } else {
                await widget.api.updateVehicle(existing.id, {
                  'plate_number': plateCtrl.text,
                  'owner_name': ownerCtrl.text,
                  'company_name': compCtrl.text.isEmpty ? null : compCtrl.text,
                  'vehicle_type': vType,
                });
              }
              if (ctx.mounted) Navigator.pop(ctx, true);
            },
            child: const Text('Save'),
          ),
        ],
      ),
    );
    if (saved == true) _load();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      floatingActionButton: FloatingActionButton.extended(
        onPressed: () => _showVehicleDialog(),
        icon: const Icon(Icons.add),
        label: const Text('Add Plate'),
      ),
      body: Column(
        children: [
          Padding(
            padding: const EdgeInsets.all(12),
            child: TextField(
              controller: _searchCtrl,
              decoration: InputDecoration(
                hintText: 'Search plate or owner...',
                prefixIcon: const Icon(Icons.search),
                suffixIcon: IconButton(
                  icon: const Icon(Icons.refresh),
                  onPressed: _load,
                ),
              ),
              onSubmitted: (_) => _load(),
            ),
          ),
          Expanded(
            child: _loading
                ? const Center(child: CircularProgressIndicator())
                : RefreshIndicator(
                    onRefresh: _load,
                    child: ListView.builder(
                      padding: const EdgeInsets.only(bottom: 84, left: 12, right: 12),
                      itemCount: _vehicles.length,
                      itemBuilder: (ctx, i) {
                        final v = _vehicles[i];
                        return Card(
                          margin: const EdgeInsets.only(bottom: 8),
                          child: ListTile(
                            title: Text(
                              v.plateNumber,
                              style: const TextStyle(
                                fontWeight: FontWeight.bold,
                                color: Color(0xFF10B981),
                              ),
                            ),
                            subtitle: Text(
                              '${v.ownerName}${v.companyName != null ? " · ${v.companyName}" : ""} (${v.vehicleType ?? "Car"})',
                            ),
                            trailing: Row(
                              mainAxisSize: MainAxisSize.min,
                              children: [
                                Switch(
                                  value: v.isActive,
                                  onChanged: (_) async {
                                    await widget.api.toggleVehicle(v.id);
                                    _load();
                                  },
                                ),
                                IconButton(
                                  icon: const Icon(Icons.edit, size: 20),
                                  onPressed: () => _showVehicleDialog(v),
                                ),
                                IconButton(
                                  icon: const Icon(Icons.delete_outline, color: Colors.redAccent, size: 20),
                                  onPressed: () async {
                                    await widget.api.deleteVehicle(v.id);
                                    _load();
                                  },
                                ),
                              ],
                            ),
                          ),
                        );
                      },
                    ),
                  ),
          ),
        ],
      ),
    );
  }
}
