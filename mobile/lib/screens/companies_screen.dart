import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';
import '../models/anpr_models.dart';
import '../services/api_service.dart';

class CompaniesScreen extends StatefulWidget {
  final ApiService api;

  const CompaniesScreen({super.key, required this.api});

  @override
  State<CompaniesScreen> createState() => _CompaniesScreenState();
}

class _CompaniesScreenState extends State<CompaniesScreen> {
  final _picker = ImagePicker();
  List<CompanyModel> _companies = [];
  bool _loading = true;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() => _loading = true);
    try {
      final list = await widget.api.listCompanies();
      if (mounted) setState(() => _companies = list);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _addCompany() async {
    final nameCtrl = TextEditingController();
    final descCtrl = TextEditingController();
    final created = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Add Company Profile'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextField(controller: nameCtrl, decoration: const InputDecoration(labelText: 'Company Name')),
            const SizedBox(height: 10),
            TextField(controller: descCtrl, decoration: const InputDecoration(labelText: 'Description')),
          ],
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(
            onPressed: () async {
              await widget.api.createCompany(nameCtrl.text.trim(), descCtrl.text.trim());
              if (ctx.mounted) Navigator.pop(ctx, true);
            },
            child: const Text('Create'),
          ),
        ],
      ),
    );
    if (created == true) _load();
  }

  Future<void> _uploadLogo(CompanyModel company) async {
    if (company.imageCount >= 5) return;
    final picked = await _picker.pickImage(source: ImageSource.gallery, imageQuality: 90);
    if (picked == null) return;
    try {
      await widget.api.uploadCompanyLogo(company.id, picked.path);
      _load();
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Upload failed: $e')));
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      floatingActionButton: FloatingActionButton.extended(
        onPressed: _addCompany,
        icon: const Icon(Icons.add_business),
        label: const Text('Add Company'),
      ),
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : RefreshIndicator(
              onRefresh: _load,
              child: ListView.builder(
                padding: const EdgeInsets.fromLTRB(12, 12, 12, 84),
                itemCount: _companies.length,
                itemBuilder: (ctx, idx) {
                  final comp = _companies[idx];
                  return Card(
                    margin: const EdgeInsets.only(bottom: 12),
                    child: Padding(
                      padding: const EdgeInsets.all(14),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            children: [
                              Expanded(
                                child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Text(
                                      comp.name,
                                      style: const TextStyle(fontSize: 16, fontWeight: FontWeight.bold),
                                    ),
                                    Text(
                                      '${comp.imageCount}/5 logo angles registered',
                                      style: const TextStyle(fontSize: 12, color: Colors.white60),
                                    ),
                                  ],
                                ),
                              ),
                              if (comp.imageCount < 5)
                                FilledButton.tonalIcon(
                                  onPressed: () => _uploadLogo(comp),
                                  icon: const Icon(Icons.upload, size: 16),
                                  label: const Text('Upload'),
                                ),
                              IconButton(
                                icon: const Icon(Icons.delete_outline, color: Colors.redAccent),
                                onPressed: () async {
                                  await widget.api.deleteCompany(comp.id);
                                  _load();
                                },
                              ),
                            ],
                          ),
                          const SizedBox(height: 10),
                          SizedBox(
                            height: 82,
                            child: ListView.separated(
                              scrollDirection: Axis.horizontal,
                              itemCount: 5,
                              separatorBuilder: (_, __) => const SizedBox(width: 8),
                              itemBuilder: (_, slot) {
                                if (slot >= comp.images.length) {
                                  return Container(
                                    width: 76,
                                    decoration: BoxDecoration(
                                      borderRadius: BorderRadius.circular(10),
                                      border: Border.all(color: Colors.white24),
                                    ),
                                    child: Center(
                                      child: Text(
                                        'Slot ${slot + 1}',
                                        style: const TextStyle(fontSize: 10, color: Colors.white38),
                                      ),
                                    ),
                                  );
                                }
                                final img = comp.images[slot];
                                return Stack(
                                  children: [
                                    ClipRRect(
                                      borderRadius: BorderRadius.circular(10),
                                      child: Image.network(
                                        widget.api.buildMediaUrl(img.fileUrl),
                                        width: 76,
                                        height: 82,
                                        fit: BoxFit.cover,
                                      ),
                                    ),
                                    Positioned(
                                      top: 2,
                                      right: 2,
                                      child: InkWell(
                                        onTap: () async {
                                          await widget.api.deleteCompanyLogoImage(comp.id, img.id);
                                          _load();
                                        },
                                        child: Container(
                                          padding: const EdgeInsets.all(3),
                                          decoration: const BoxDecoration(
                                            color: Colors.black87,
                                            shape: BoxShape.circle,
                                          ),
                                          child: const Icon(Icons.close, size: 13, color: Colors.redAccent),
                                        ),
                                      ),
                                    ),
                                  ],
                                );
                              },
                            ),
                          ),
                        ],
                      ),
                    ),
                  );
                },
              ),
            ),
    );
  }
}
