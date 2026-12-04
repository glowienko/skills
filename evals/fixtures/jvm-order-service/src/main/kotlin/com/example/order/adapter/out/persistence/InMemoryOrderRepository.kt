package com.example.order.adapter.out.persistence

import com.example.order.domain.Order
import com.example.order.domain.OrderId
import com.example.order.domain.OrderRepository
import java.util.concurrent.ConcurrentHashMap

class InMemoryOrderRepository : OrderRepository {
    private val store = ConcurrentHashMap<OrderId, Order>()

    override fun save(order: Order): Order {
        store[order.id] = order
        return order
    }

    override fun findById(id: OrderId): Order? = store[id]

    override fun findAll(): List<Order> = store.values.sortedBy { it.id.value }
}
