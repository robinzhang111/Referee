#pragma once
#include <algorithm>
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <stdexcept>
#include <vector>

namespace edge {
template<class T>
class SpscRingBuffer {
    static_assert(std::atomic<size_t>::is_always_lock_free);
    std::vector<T> data_;
    alignas(64) std::atomic<size_t> write_{0};
    alignas(64) std::atomic<size_t> read_{0};

    static size_t Round(size_t n) {
        if (!n || n > SIZE_MAX / 2) throw std::invalid_argument("ring capacity");
        size_t capacity = 1;
        while (capacity < n) capacity *= 2;
        return capacity;
    }

public:
    explicit SpscRingBuffer(size_t n) : data_(Round(n)) {}
    size_t Capacity() const { return data_.size(); }
    size_t AvailableRead() const {
        const auto read = read_.load(std::memory_order_acquire);
        return write_.load(std::memory_order_acquire) - read;
    }
    size_t AvailableWrite() const { return Capacity() - AvailableRead(); }
    // Reset only while both endpoints are stopped.
    void Reset() { read_ = write_ = 0; }

    size_t PushBulk(const T* src, size_t count) {
        const auto pos = write_.load(std::memory_order_relaxed);
        count = std::min(count, Capacity() - (pos - read_.load(std::memory_order_acquire)));
        for (size_t i = 0; i < count; ++i)
            data_[(pos + i) & (Capacity() - 1)] = src[i];
        write_.store(pos + count, std::memory_order_release);
        return count;
    }
    size_t PopBulk(T* dst, size_t count) {
        const auto pos = read_.load(std::memory_order_relaxed);
        count = std::min(count, write_.load(std::memory_order_acquire) - pos);
        for (size_t i = 0; i < count; ++i)
            dst[i] = data_[(pos + i) & (Capacity() - 1)];
        read_.store(pos + count, std::memory_order_release);
        return count;
    }
    bool Push(const T& value) { return PushBulk(&value, 1) == 1; }
    bool Pop(T* value) { return PopBulk(value, 1) == 1; }
    bool Pop(T& value) { return Pop(&value); }
};
} // namespace edge
