#pragma once
#include <map>
#include <set>
#include <vector>
#include "account.hpp"

namespace bank {

enum class TxKind { Deposit, Withdraw, Transfer };

struct TxRecord {
    std::string tx_id;
    TxKind kind;
    std::string from;   // empty for deposit
    std::string to;     // empty for withdraw
    Cents amount;
};

class Ledger {
public:
    void open_account(const std::string &id, Cents opening = 0, Cents limit = 100000);
    Account *find(const std::string &id);
    TxStatus deposit(const std::string &tx_id, const std::string &acct, Cents amount);
    TxStatus withdraw(const std::string &tx_id, const std::string &acct, Cents amount);
    TxStatus transfer(const std::string &tx_id, const std::string &from, const std::string &to, Cents amount);
    TxStatus rollback(const std::string &tx_id);
    std::size_t history_size() const { return history_.size(); }
    // NOTE: not thread-safe; callers are expected to serialise access.
private:
    std::map<std::string, Account> accounts_;
    std::set<std::string> seen_ids_;
    std::vector<TxRecord> history_;
};
}  // namespace bank
