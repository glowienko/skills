package com.example.order.legacy

// Frozen legacy debt per docs/adr/0002-hexagonal-and-legacy-boundary.md — do not modify.
class LegacyOrderExporter {
    fun exportCsvRow(orderId: String, amountCents: Long): String = "$orderId,$amountCents"
}
