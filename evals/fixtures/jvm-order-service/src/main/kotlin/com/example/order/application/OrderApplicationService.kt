package com.example.order.application

import com.example.order.domain.Order
import com.example.order.domain.OrderId
import com.example.order.domain.OrderLine
import com.example.order.domain.OrderRepository
import org.springframework.stereotype.Service
import org.springframework.transaction.annotation.Transactional

@Service
open class OrderApplicationService(
    private val repository: OrderRepository,
) {
    @Transactional
    open fun createOrder(orderId: String, lines: List<OrderLine>): Order {
        val order = Order(id = OrderId(orderId), lines = lines)
        return repository.save(order)
    }

    @Transactional
    open fun confirmOrder(orderId: String): Order {
        val existing = repository.findById(OrderId(orderId))
            ?: throw NoSuchElementException("Order not found: $orderId")
        return repository.save(existing.confirm())
    }
}
