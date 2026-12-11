#include <gtest/gtest.h>
#include <limits>
#include "ledger.hpp"
using namespace bank;

TEST(Account, WithdrawExactBalance) { Account a("a", 500); EXPECT_EQ(a.withdraw(500), TxStatus::Ok); EXPECT_EQ(a.balance(), 0); }
TEST(Account, DailyLimitBoundary) { Account a("a", 1000, 300); EXPECT_EQ(a.withdraw(300), TxStatus::Ok); a.new_day(); EXPECT_EQ(a.withdraw(300), TxStatus::Ok); EXPECT_EQ(a.withdraw(1), TxStatus::LimitExceeded); }
TEST(Account, DepositOverflow) { Account a("a", std::numeric_limits<Cents>::max()); EXPECT_EQ(a.deposit(1), TxStatus::Overflow); }
TEST(Account, ZeroDepositInvalid) { Account a("a", 0); EXPECT_EQ(a.deposit(0), TxStatus::InvalidAmount); }
TEST(Ledger, DuplicateDeposit) { Ledger l; l.open_account("a"); EXPECT_EQ(l.deposit("t1", "a", 10), TxStatus::Ok); EXPECT_EQ(l.deposit("t1", "a", 10), TxStatus::Duplicate); EXPECT_EQ(l.find("a")->balance(), 10); }
TEST(Ledger, FailedTransferRestoresSource) {
    Ledger l; l.open_account("a", 100); l.open_account("b", std::numeric_limits<Cents>::max()); l.find("b")->deposit(0);
    EXPECT_EQ(l.transfer("t", "a", "b", 10), TxStatus::Overflow); EXPECT_EQ(l.find("a")->balance(), 100); EXPECT_EQ(l.find("a")->withdrawn_today(), 0);
}
TEST(Ledger, SelfTransferRejected) { Ledger l; l.open_account("a", 100); EXPECT_EQ(l.transfer("t", "a", "a", 10), TxStatus::InvalidAmount); }
TEST(Ledger, RollbackDepositWithSpentFunds) {
    Ledger l; l.open_account("a", 0); l.deposit("d", "a", 100); l.withdraw("w", "a", 60);
    EXPECT_EQ(l.rollback("d"), TxStatus::InsufficientFunds); EXPECT_EQ(l.find("a")->balance(), 40);
}
TEST(Ledger, RollbackTransfer) { Ledger l; l.open_account("a", 100); l.open_account("b", 0); l.transfer("t", "a", "b", 30); EXPECT_EQ(l.rollback("t"), TxStatus::Ok); EXPECT_EQ(l.find("a")->balance(), 100); EXPECT_EQ(l.find("b")->balance(), 0); }
