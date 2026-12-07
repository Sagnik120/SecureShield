import { Link, Route, Routes } from 'react-router-dom'
import { AdaptiveLayout, AdminLayout, CustomerLayout, PublicLayout } from '@/components/layout'
import { Empty } from '@/components/ui'
import Home from '@/pages/public/Home'
import { AdminLogin, Login, Register } from '@/pages/public/Auth'
import { ComparePlans, ExplorePlans, PlanDetails } from '@/pages/customer/Plans'
import { ConfirmationPage, PaymentPage, PremiumBreakdownPage, ProposalPage, UnderwritingPage } from '@/pages/customer/Purchase'
import { ClaimDetail, ClaimTracker, CustomerDashboard, MyPolicies, Profile, RaiseClaim } from '@/pages/customer/Account'
import { AskSecureShield, PlanAdvisor } from '@/pages/customer/AI'
import { AdminAuditLog, AdminDashboard, AdminPlans, AdminRatingFactors } from '@/pages/admin/Admin'

function NotFound() {
  return (
    <PublicLayout>
      <div className="mx-auto max-w-xl px-4 py-16">
        <div className="card"><Empty title="Page not found" text="The page you’re looking for doesn’t exist." action={<Link to="/" className="btn btn-dark btn-sm">Go home</Link>} /></div>
      </div>
    </PublicLayout>
  )
}

export default function App() {
  return (
    <Routes>
      {/* Public */}
      <Route element={<PublicLayout />}>
        <Route path="/" element={<Home />} />
      </Route>
      <Route path="/login" element={<Login />} />
      <Route path="/register" element={<Register />} />
      <Route path="/admin/login" element={<AdminLogin />} />

      {/* Public when signed out, dashboard shell when a customer is signed in */}
      <Route element={<AdaptiveLayout />}>
        <Route path="/plans" element={<ExplorePlans />} />
        <Route path="/plans/:id" element={<PlanDetails />} />
        <Route path="/compare" element={<ComparePlans />} />
        <Route path="/advisor" element={<PlanAdvisor />} />
        <Route path="/ask" element={<AskSecureShield />} />
      </Route>

      {/* Customer (sign-in required) */}
      <Route path="/app" element={<CustomerLayout />}>
        <Route index element={<CustomerDashboard />} />
        <Route path="quote" element={<PremiumBreakdownPage />} />
        <Route path="proposal/:ref" element={<ProposalPage />} />
        <Route path="underwriting/:id" element={<UnderwritingPage />} />
        <Route path="payment/:id" element={<PaymentPage />} />
        <Route path="confirmation/:id" element={<ConfirmationPage />} />
        <Route path="policies" element={<MyPolicies />} />
        <Route path="claims" element={<ClaimTracker />} />
        <Route path="claims/new" element={<RaiseClaim />} />
        <Route path="claims/:id" element={<ClaimDetail />} />
        <Route path="profile" element={<Profile />} />
      </Route>

      {/* Admin */}
      <Route path="/admin" element={<AdminLayout />}>
        <Route index element={<AdminDashboard />} />
        <Route path="plans" element={<AdminPlans />} />
        <Route path="rating-factors" element={<AdminRatingFactors />} />
        <Route path="audit-log" element={<AdminAuditLog />} />
      </Route>

      <Route path="*" element={<NotFound />} />
    </Routes>
  )
}
