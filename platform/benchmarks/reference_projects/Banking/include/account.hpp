#pragma once
#include <cstdint>
#include <string>

namespace bank {

using Cents = std::int64_t;  // all money in minor units

enum class TxStatus { Ok, InvalidAmount, InsufficientFunds, LimitExceeded, Duplicate, AccountFrozen, Overflow, NotFound };

class Account {
public:
    explicit Account(std::string id, Cents opening = 0, Cents daily_limit = 100000);
    const std::string &id() const { return id_; }
    Cents balance() const { return balance_; }
    Cents withdrawn_today() const { return withdrawn_today_; }
    bool frozen() const { return frozen_; }
    void freeze() { frozen_ = true; }
    void unfreeze() { frozen_ = false; }
    void new_day() { withdrawn_today_ = 0; }
    TxStatus deposit(Cents amount);
    TxStatus withdraw(Cents amount);
    // used by rollback only; no validation
    void force_adjust(Cents delta, Cents withdrawn_delta) { balance_ += delta; withdrawn_today_ += withdrawn_delta; }
private:
    std::string id_;
    Cents balance_;
    Cents daily_limit_;
    Cents withdrawn_today_ = 0;
    bool frozen_ = false;
};
}  // namespace bank
