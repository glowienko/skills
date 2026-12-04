package com.example.order.domain

@JvmInline
value class OrderId(val value: String) {
    init {
        require(value.isNotBlank()) { "OrderId must not be blank" }
    }
}

enum class OrderStatus {
    DRAFT,
    CONFIRMED,
    CANCELLED,
}

data class OrderLine(
    val sku: String,
    val quantity: Int,
    val unitPriceCents: Long,
) {
    init {
        require(sku.isNotBlank()) { "sku must not be blank" }
        require(quantity > 0) { "quantity must be positive: $quantity" }
        require(unitPriceCents >= 0L) { "unitPriceCents must be non-negative: $unitPriceCents" }
    }

    fun lineTotalCents(): Long = quantity.toLong() * unitPriceCents
}

data class Order(
    val id: OrderId,
    val lines: List<OrderLine>,
    val status: OrderStatus = OrderStatus.DRAFT,
) {
    init {
        require(lines.isNotEmpty()) { "Order must contain at least one line" }
    }

    fun subtotalCents(): Long = lines.sumOf { it.lineTotalCents() }

    fun confirm(): Order {
        require(status == OrderStatus.DRAFT) { "Only DRAFT orders can be confirmed (was $status)" }
        return copy(status = OrderStatus.CONFIRMED)
    }
}

interface OrderRepository {
    fun save(order: Order): Order
    fun findById(id: OrderId): Order?
    fun findAll(): List<Order>
}
