import { useEffect, useState } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router";
import {
  ArrowLeft,
  BarChart3,
  Briefcase,
  Building,
  Calendar,
  CheckSquare,
  ChevronUp,
  ChevronsLeft,
  ChevronsRight,
  FileText,
  LogOut,
  Menu,
  Search,
  Shield,
  UserCheck,
  UserCog,
  Users as UsersIcon,
  X,
} from "lucide-react";
import { Badge } from "@/shared/components/ui/Badge";
import { CommandPalette, type CommandItem } from "@/shared/components/ui/CommandPalette";
import { AmbientBackdrop, GLASS_BAR, GLASS_LAYER } from "@/shared/components/ui/Glass";
import { MockDataBadge } from "@/shared/components/ui/MockDataIndicator";
import { useAuth } from "@/features/auth/AuthProvider";
import type { AuthAccount, EmployeeRole } from "@/features/auth/types";

interface NavItem {
  label: string;
  path: string;
  icon: typeof Briefcase;
  isMock?: boolean;
}

interface NavGroup {
  label: string;
  items: NavItem[];
}

const ROLE_LABELS: Record<EmployeeRole, string> = {
  HR: "Tuyển dụng (HR)",
  INTERVIEWER: "Người phỏng vấn",
  DEPT_MANAGER: "Quản lý bộ phận",
  PROBATION: "Thử việc",
};

const ACCOUNT_ITEM: NavItem = { label: "Tài khoản của tôi", path: "/app/account", icon: UserCheck };

function navigationFor(account: AuthAccount): NavGroup[] {
  if (account.accountType === "ADMIN") {
    return [
      {
        label: "Quản trị",
        items: [
          { label: "Quản lý Người dùng & Quyền", path: "/app/admin/users", icon: UserCog },
          { label: "Nhật ký kiểm toán", path: "/app/admin/logs", icon: Shield },
        ],
      },
      { label: "Cá nhân", items: [ACCOUNT_ITEM] },
    ];
  }

  const groups: NavGroup[] = [];
  if (account.roles.includes("HR")) {
    groups.push({
      label: "Tuyển dụng",
      items: [
        { label: "Tổng quan Tuyển dụng", path: "/app/hr", icon: BarChart3, isMock: true },
        { label: "Tin tuyển dụng & Tiêu chí", path: "/app/hr/jobs", icon: Briefcase, isMock: false },
        { label: "Pipeline Hồ sơ ứng tuyển", path: "/app/hr/applications", icon: UsersIcon, isMock: false },
        { label: "Lịch phỏng vấn", path: "/app/hr/interviews", icon: Calendar, isMock: true },
        { label: "Báo cáo & Phễu tuyển dụng", path: "/app/hr/reports", icon: FileText, isMock: true },
      ],
    });
  }
  if (account.roles.includes("INTERVIEWER")) {
    groups.push({
      label: "Phỏng vấn",
      items: [
        { label: "Lịch phỏng vấn của tôi", path: "/app/interviewer", icon: Calendar, isMock: true },
        { label: "Chấm điểm phỏng vấn", path: "/app/interviewer/evaluations", icon: UserCheck, isMock: true },
      ],
    });
  }
  if (account.roles.includes("DEPT_MANAGER")) {
    groups.push({
      label: "Quản lý bộ phận",
      items: [
        { label: "Quản lý Đợt thử việc", path: "/app/manager", icon: Building, isMock: true },
        { label: "Giao task & Đánh giá bài", path: "/app/manager/tasks", icon: CheckSquare, isMock: true },
      ],
    });
  }
  if (account.roles.includes("PROBATION")) {
    groups.push({
      label: "Thử việc",
      items: [
        { label: "Nhiệm vụ & Tiến độ của tôi", path: "/app/trainee", icon: CheckSquare, isMock: true },
      ],
    });
  }

  groups.push({ label: "Cá nhân", items: [ACCOUNT_ITEM] });
  return groups;
}

function roleBadge(account: AuthAccount): string {
  if (account.accountType === "ADMIN") return "Quản trị viên";
  return account.roles.map((r) => ROLE_LABELS[r] ?? r).join(", ") || "Nhân viên";
}

interface SidebarContentProps {
  account: AuthAccount;
  groups: NavGroup[];
  collapsed: boolean;
  onToggleCollapsed?: () => void;
  onNavigate?: () => void;
  onOpenPalette: () => void;
  onLogout: () => void;
}

function SidebarContent({
  account,
  groups,
  collapsed,
  onToggleCollapsed,
  onNavigate,
  onOpenPalette,
  onLogout,
}: SidebarContentProps) {
  const [userMenuOpen, setUserMenuOpen] = useState(false);

  return (
    <div className="flex h-full flex-col">
      {/* Brand */}
      <div className="flex h-16 items-center justify-between border-b border-line px-4">
        <Link to="/app" onClick={onNavigate} className="flex items-center gap-2.5 overflow-hidden">
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-brand text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.25)]">
            <Briefcase className="h-4 w-4" />
          </span>
          {!collapsed && (
            <div className="truncate">
              <span className="block text-sm font-semibold tracking-tight text-ink">HR_Chan</span>
              <span className="block text-[11px] text-ink-subtle">Hệ thống nội bộ</span>
            </div>
          )}
        </Link>
        {onToggleCollapsed && (
          <button
            type="button"
            onClick={onToggleCollapsed}
            aria-label={collapsed ? "Mở rộng thanh điều hướng" : "Thu gọn thanh điều hướng"}
            className="hidden rounded-control p-1 text-ink-subtle hover:bg-white/60 hover:text-ink md:inline-flex"
          >
            {collapsed ? <ChevronsRight className="h-4 w-4" /> : <ChevronsLeft className="h-4 w-4" />}
          </button>
        )}
      </div>

      {/* Quick Search Trigger */}
      <div className="p-3">
        <button
          type="button"
          onClick={onOpenPalette}
          className={`flex w-full items-center gap-2 rounded-control border border-line bg-surface/60 text-xs text-ink-muted transition-colors hover:border-line-strong hover:bg-surface ${
            collapsed ? "justify-center px-2 py-2" : "px-3 py-2"
          }`}
          title="Tìm kiếm nhanh (Ctrl+K)"
        >
          <Search className="h-3.5 w-3.5 shrink-0 text-ink-subtle" />
          {!collapsed && (
            <>
              <span className="flex-1 text-left">Tìm nhanh...</span>
              <kbd className="rounded border border-line bg-canvas px-1.5 py-0.5 text-[10px] font-mono text-ink-subtle">
                ⌘K
              </kbd>
            </>
          )}
        </button>
      </div>

      {/* Navigation */}
      <nav className="flex-1 space-y-5 overflow-y-auto px-3 py-2">
        {groups.map((group) => (
          <div key={group.label} className="space-y-1">
            {!collapsed && (
              <p className="px-2 pb-1 text-[11px] font-medium tracking-wider text-ink-subtle uppercase">
                {group.label}
              </p>
            )}
            {group.items.map((item) => {
              const Icon = item.icon;
              return (
                <NavLink
                  key={item.path}
                  to={item.path}
                  end={item.path === "/app" || item.path === "/app/hr"}
                  onClick={onNavigate}
                  title={collapsed ? item.label : undefined}
                  className={({ isActive }) =>
                    `group relative flex items-center gap-2.5 rounded-control text-sm transition-all ${
                      collapsed ? "justify-center p-2.5" : "px-3 py-2"
                    } ${
                      isActive
                        ? "bg-brand text-white shadow-[0_1px_2px_rgba(0,0,0,0.06),inset_0_1px_0_rgba(255,255,255,0.2)] font-medium"
                        : "text-ink hover:bg-white/60"
                    }`
                  }
                >
                  {({ isActive }) => (
                    <>
                      <Icon className={`h-4 w-4 shrink-0 ${isActive ? "text-white" : "text-ink-muted group-hover:text-ink"}`} />
                      {!collapsed && (
                        <>
                          <span className="flex-1 truncate">{item.label}</span>
                          {item.isMock && (
                            <MockDataBadge variant="sidebar" className={isActive ? "!text-white/80 !border-white/30" : ""} />
                          )}
                        </>
                      )}
                    </>
                  )}
                </NavLink>
              );
            })}
          </div>
        ))}
      </nav>

      {/* User Card */}
      <div className="relative border-t border-line p-3">
        {userMenuOpen && (
          <div
            className={`absolute bottom-full mb-2 rounded-2xl border border-line bg-surface p-1 shadow-lg ${
              collapsed ? "left-3 w-56" : "left-3 right-3"
            }`}
          >
            <Link
              to="/app/account"
              onClick={() => {
                setUserMenuOpen(false);
                onNavigate?.();
              }}
              className="flex items-center gap-2 rounded-control px-3 py-2 text-xs font-medium text-ink hover:bg-white/70"
            >
              <UserCheck className="h-3.5 w-3.5 text-ink-muted" /> Xem thông tin tài khoản
            </Link>
            <button
              type="button"
              onClick={() => {
                setUserMenuOpen(false);
                onLogout();
              }}
              className="flex w-full items-center gap-2 rounded-control px-3 py-2 text-xs font-medium text-danger-ink hover:bg-danger-surface/60"
            >
              <LogOut className="h-3.5 w-3.5" /> Đăng xuất
            </button>
          </div>
        )}

        <button
          type="button"
          onClick={() => setUserMenuOpen((open) => !open)}
          className={`flex w-full items-center gap-2.5 rounded-control p-2 text-left transition-colors hover:bg-white/60 ${
            collapsed ? "justify-center" : ""
          }`}
          aria-expanded={userMenuOpen}
          aria-label="Menu tài khoản"
        >
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-brand-surface font-semibold text-brand text-xs">
            {account.fullName.charAt(0).toUpperCase()}
          </span>
          {!collapsed && (
            <div className="min-w-0 flex-1">
              <p className="truncate text-xs font-medium text-ink">{account.fullName}</p>
              <p className="truncate text-[11px] text-ink-subtle">{account.email}</p>
            </div>
          )}
          {!collapsed && <ChevronUp className={`h-3.5 w-3.5 text-ink-subtle transition-transform ${userMenuOpen ? "" : "rotate-180"}`} />}
        </button>

        {!collapsed && (
          <button
            type="button"
            onClick={onToggleCollapsed}
            className="mt-2 flex w-full items-center justify-center gap-1.5 rounded-control py-1 text-[11px] text-ink-subtle hover:text-ink"
          >
            <ChevronsLeft className="h-3.5 w-3.5" />
            Thu gọn
          </button>
        )}
      </div>
    </div>
  );
}

// Các trang này dùng API thật nên không hiện cảnh báo dữ liệu minh họa.
// Những màn hình tuyển dụng chưa tích hợp API vẫn giữ cảnh báo để tránh hiểu nhầm.
const API_BACKED_PATHS = new Set(["/app/hr/jobs", "/app/account"]);

export function DashboardLayout() {
  const { account, logout } = useAuth();
  const location = useLocation();
  const [collapsed, setCollapsed] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setPaletteOpen((open) => !open);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  if (!account) return null;

  const groups = navigationFor(account);

  const commands: CommandItem[] = groups.flatMap((group) =>
    group.items.map((item) => ({ label: item.label, to: item.path, icon: item.icon, group: group.label })),
  );

  const handleLogout = async () => {
    await logout();
  };

  return (
    <div className="relative isolate flex min-h-screen bg-canvas text-ink">
      <AmbientBackdrop />

      {/* Desktop Sidebar with Liquid Glass */}
      <aside
        className={`relative z-20 hidden md:block transition-[width] duration-200 ease-out p-3 ${
          collapsed ? "w-20" : "w-64"
        }`}
      >
        <div className={`sticky top-3 h-[calc(100vh-24px)] rounded-3xl ${GLASS_LAYER}`}>
          <SidebarContent
            account={account}
            groups={groups}
            collapsed={collapsed}
            onToggleCollapsed={() => setCollapsed((c) => !c)}
            onOpenPalette={() => setPaletteOpen(true)}
            onLogout={handleLogout}
          />
        </div>
      </aside>

      {/* Mobile Drawer */}
      {drawerOpen && (
        <div className="fixed inset-0 z-50 md:hidden">
          <div
            className="fixed inset-0 bg-ink/30 backdrop-blur-xs transition-opacity"
            onClick={() => setDrawerOpen(false)}
          />
          <div className="fixed inset-y-0 left-0 w-72 max-w-[85vw] p-3">
            <div className={`h-full rounded-3xl ${GLASS_LAYER}`}>
              <div className="flex h-14 items-center justify-between border-b border-line px-4">
                <span className="text-sm font-semibold text-ink">Điều hướng</span>
                <button
                  type="button"
                  onClick={() => setDrawerOpen(false)}
                  className="rounded-control p-1 text-ink-subtle hover:text-ink"
                  aria-label="Đóng thanh điều hướng"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <SidebarContent
                account={account}
                groups={groups}
                collapsed={false}
                onNavigate={() => setDrawerOpen(false)}
                onOpenPalette={() => {
                  setDrawerOpen(false);
                  setPaletteOpen(true);
                }}
                onLogout={handleLogout}
              />
            </div>
          </div>
        </div>
      )}

      {/* Main Content Area */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Top App Bar */}
        <header className="sticky top-3 z-30 px-3 sm:px-6">
          <div className={`flex h-14 items-center justify-between gap-3 rounded-2xl px-4 ${GLASS_BAR}`}>
            <div className="flex items-center gap-3">
              <button
                type="button"
                onClick={() => setDrawerOpen(true)}
                className="rounded-control p-1.5 text-ink hover:bg-white/60 md:hidden"
                aria-label="Mở menu"
              >
                <Menu className="h-5 w-5" />
              </button>
              <Link
                to="/"
                className="hidden items-center gap-1.5 text-xs text-ink-subtle hover:text-ink lg:inline-flex"
              >
                <ArrowLeft className="h-3 w-3" /> Cổng ứng viên
              </Link>
            </div>

            <div className="flex items-center gap-2.5">
              <Badge variant="neutral" size="sm" className="hidden sm:inline-flex">
                {roleBadge(account)}
              </Badge>
              <button
                type="button"
                onClick={() => setPaletteOpen(true)}
                className="inline-flex h-9 items-center gap-2 rounded-control border border-line bg-surface/70 px-3 text-xs text-ink-subtle transition-colors hover:border-line-strong hover:bg-surface"
              >
                <Search className="h-3.5 w-3.5 text-ink-subtle" />
                <span className="hidden sm:inline">Tìm kiếm</span>
                <kbd className="hidden rounded border border-line bg-canvas px-1 text-[10px] sm:inline">
                  ⌘K
                </kbd>
              </button>
              <button
                type="button"
                onClick={handleLogout}
                className="hidden h-9 cursor-pointer items-center gap-1.5 rounded-control px-3 text-[13px] font-medium text-ink-muted transition-colors hover:bg-white/60 hover:text-ink sm:inline-flex"
              >
                <LogOut className="h-4 w-4" /> Đăng xuất
              </button>
            </div>
          </div>
        </header>

        <main className="flex-1 px-3 pb-10 pt-6 sm:px-6">
          <div className="mx-auto max-w-7xl space-y-6">
            {account.accountType === "EMPLOYEE" && !API_BACKED_PATHS.has(location.pathname.replace(/\/+$/, "")) && (
              <p className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs text-amber-900">
                Dữ liệu nghiệp vụ trên các màn hình này là dữ liệu minh họa đóng gói trong ứng
                dụng, không phải dữ liệu được bảo vệ bởi API. Phân quyền máy chủ chỉ áp dụng cho
                tài khoản, phiên đăng nhập và nhật ký kiểm toán.
              </p>
            )}
            <Outlet />
          </div>
        </main>
      </div>

      <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} items={commands} />
    </div>
  );
}
