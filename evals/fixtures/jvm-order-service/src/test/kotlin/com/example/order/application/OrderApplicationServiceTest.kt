package com.example.order.application

import com.example.order.adapter.out.persistence.InMemoryOrderRepository
import com.example.order.domain.OrderLine
import com.example.order.domain.OrderStatus
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Test

class OrderApplicationServiceTest {
    @Test
    fun `create and confirm order transitions draft to confirmed`() {
        val repo = InMemoryOrderRepository()
        val service = OrderApplicationService(repo)

        val created = service.createOrder("ord-1", listOf(OrderLine("SKU-1", 2, 1_250L)))
        assertEquals(OrderStatus.DRAFT, created.status)
        assertEquals(2_500L, created.subtotalCents())

        val confirmed = service.confirmOrder("ord-1")
        assertEquals(OrderStatus.CONFIRMED, confirmed.status)
    }
}
