#include "ledger.hpp"

namespace bank {

void Ledger::open_account(const std::string &id, Cents opening, Cents limit)
{
    accounts_.insert_or_assign(id, Account(id, opening, limit));
}

Account *Ledger::find(const std::string &id)
{
    auto it = accounts_.find(id);
    return it == accounts_.end() ? nullptr : &it->second;
}

TxStatus Ledger::deposit(const std::string &tx_id, const std::string &acct, Cents amount)
{
    Account *a = find(acct);
    if (!a) return TxStatus::NotFound;
    if (seen_ids_.count(tx_id)) return TxStatus::Duplicate;
    TxStatus s = a->deposit(amount);
    if (s == TxStatus::Ok) {
        seen_ids_.insert(tx_id);
        history_.push_back({tx_id, TxKind::Deposit, "", acct, amount});
    }
    return s;
}

TxStatus Ledger::withdraw(const std::string &tx_id, const std::string &acct, Cents amount)
{
    Account *a = find(acct);
    if (!a) return TxStatus::NotFound;
    if (seen_ids_.count(tx_id)) return TxStatus::Duplicate;
    TxStatus s = a->withdraw(amount);
    if (s == TxStatus::Ok) {
        seen_ids_.insert(tx_id);
        history_.push_back({tx_id, TxKind::Withdraw, acct, "", amount});
    }
    return s;
}

TxStatus Ledger::transfer(const std::string &tx_id, const std::string &from, const std::string &to, Cents amount)
{
    Account *src = find(from);
    Account *dst = find(to);
    if (!src || !dst) return TxStatus::NotFound;
    if (from == to) return TxStatus::InvalidAmount;
    if (seen_ids_.count(tx_id)) return TxStatus::Duplicate;
    TxStatus s = src->withdraw(amount);
    if (s != TxStatus::Ok) return s;
    s = dst->deposit(amount);
    if (s != TxStatus::Ok) {
        src->force_adjust(amount, -amount);  // undo the withdrawal
        return s;
    }
    seen_ids_.insert(tx_id);
    history_.push_back({tx_id, TxKind::Transfer, from, to, amount});
    return TxStatus::Ok;
}

TxStatus Ledger::rollback(const std::string &tx_id)
{
    for (auto it = history_.begin(); it != history_.end(); ++it) {
        if (it->tx_id != tx_id) continue;
        Account *f = it->from.empty() ? nullptr : find(it->from);
        Account *t = it->to.empty() ? nullptr : find(it->to);
        if (t && t->balance() < it->amount) return TxStatus::InsufficientFunds;
        if (f) f->force_adjust(it->amount, -it->amount);
        if (t) t->force_adjust(-it->amount, 0);
        history_.erase(it);
        return TxStatus::Ok;
    }
    return TxStatus::NotFound;
}
}  // namespace bank
