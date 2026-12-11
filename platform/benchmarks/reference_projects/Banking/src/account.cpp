#include "account.hpp"
#include <limits>

namespace bank {

Account::Account(std::string id, Cents opening, Cents daily_limit)
    : id_(std::move(id)), balance_(opening), daily_limit_(daily_limit) {}

TxStatus Account::deposit(Cents amount)
{
    if (frozen_) return TxStatus::AccountFrozen;
    if (amount <= 0) return TxStatus::InvalidAmount;
    if (balance_ > std::numeric_limits<Cents>::max() - amount) return TxStatus::Overflow;
    balance_ += amount;
    return TxStatus::Ok;
}

TxStatus Account::withdraw(Cents amount)
{
    if (frozen_) return TxStatus::AccountFrozen;
    if (amount <= 0) return TxStatus::InvalidAmount;
    if (amount > balance_) return TxStatus::InsufficientFunds;
    if (withdrawn_today_ + amount > daily_limit_) return TxStatus::LimitExceeded;
    balance_ -= amount;
    withdrawn_today_ += amount;
    return TxStatus::Ok;
}
}  // namespace bank
