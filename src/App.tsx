/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { Suspense, lazy, useState } from 'react';
import { InfinityPreloader } from './components/common/InfinityPreloader';
import { Sidebar } from './components/common/Sidebar';
import { TopNav } from './components/common/TopNav';
import { ToastStack } from './components/common/UIPrimitives';
import { CRMProvider, useCRM } from './context/CRMContext';

const AddSellerPropertyPage = lazy(() => import('./pages/AddSellerPropertyPage').then(m => ({ default: m.AddSellerPropertyPage })));
const DashboardPage = lazy(() => import('./pages/DashboardPage').then(m => ({ default: m.DashboardPage })));
const DealsPage = lazy(() => import('./pages/DealsPage').then(m => ({ default: m.DealsPage })));
const FollowUpsPage = lazy(() => import('./pages/FollowUpsPage').then(m => ({ default: m.FollowUpsPage })));
const InvestmentsPage = lazy(() => import('./pages/InvestmentsPage').then(m => ({ default: m.InvestmentsPage })));
const LeadProfilePage = lazy(() => import('./pages/LeadProfilePage').then(m => ({ default: m.LeadProfilePage })));
const LeadsPage = lazy(() => import('./pages/LeadsPage').then(m => ({ default: m.LeadsPage })));
const LoginPage = lazy(() => import('./pages/LoginPage').then(m => ({ default: m.LoginPage })));
const ProfilePage = lazy(() => import('./pages/ProfilePage').then(m => ({ default: m.ProfilePage })));
const PropertiesPage = lazy(() => import('./pages/PropertiesPage').then(m => ({ default: m.PropertiesPage })));
const PropertyProfilePage = lazy(() => import('./pages/PropertyProfilePage').then(m => ({ default: m.PropertyProfilePage })));
const PublicPropertySubmissionPage = lazy(() => import('./pages/PublicPropertySubmissionPage').then(m => ({ default: m.PublicPropertySubmissionPage })));
const AdminSubmissionsPage = lazy(() => import('./pages/AdminSubmissionsPage').then(m => ({ default: m.AdminSubmissionsPage })));
const RentalsPage = lazy(() => import('./pages/RentalsPage').then(m => ({ default: m.RentalsPage })));
const ReportsPage = lazy(() => import('./pages/ReportsPage').then(m => ({ default: m.ReportsPage })));
const RunningPropertiesPage = lazy(() => import('./pages/RunningPropertiesPage').then(m => ({ default: m.RunningPropertiesPage })));
const SellerProfilePage = lazy(() => import('./pages/SellerProfilePage').then(m => ({ default: m.SellerProfilePage })));
const SellersPage = lazy(() => import('./pages/SellersPage').then(m => ({ default: m.SellersPage })));
const SettingsPage = lazy(() => import('./pages/SettingsPage').then(m => ({ default: m.SettingsPage })));

const CRMWorkspace: React.FC = () => {
  const { route, isLoading, isAuthenticated, currentUser } = useCRM();
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);

  // If unauthenticated, display Public Property Submission or pure Login view
  if (!isAuthenticated) {
    if (route.page === 'public-submission') {
      return (
        <div className="min-h-screen bg-[#F1F0E8] text-[#20251F] py-8 px-4">
          <InfinityPreloader visible={isLoading} />
          <Suspense fallback={<InfinityPreloader visible={true} />}>
            <PublicPropertySubmissionPage />
          </Suspense>
          <ToastStack />
        </div>
      );
    }
    return (
      <div className="min-h-screen bg-[#F1F0E8] text-[#20251F]">
        <InfinityPreloader visible={isLoading} />
        <Suspense fallback={<InfinityPreloader visible={true} />}>
          <LoginPage />
        </Suspense>
        <ToastStack />
      </div>
    );
  }

  // Wait for authenticated user profile to resolve before mounting workspace
  if (!currentUser) {
    return (
      <div className="min-h-screen bg-[#F1F0E8] text-[#20251F]">
        <InfinityPreloader visible={true} />
        <ToastStack />
      </div>
    );
  }

  const renderPage = () => {
    switch (route.page) {
      case 'login':
      case 'dashboard':
        return <DashboardPage />;
      case 'profile':
        return <ProfilePage />;
      case 'properties':
        return <PropertiesPage />;
      case 'property-detail':
        return <PropertyProfilePage />;
      case 'register-property':
        return <AddSellerPropertyPage />;
      case 'admin-submissions':
        return <AdminSubmissionsPage />;
      case 'public-submission':
        return <PublicPropertySubmissionPage />;
      case 'leads':
        return <LeadsPage />;
      case 'lead-detail':
        return <LeadProfilePage />;
      case 'sellers':
        return <SellersPage />;
      case 'seller-detail':
        return <SellerProfilePage />;
      case 'running-properties':
        return <RunningPropertiesPage />;
      case 'follow-ups':
        return <FollowUpsPage />;
      case 'deals':
        return <DealsPage />;
      case 'investments':
        return <InvestmentsPage />;
      case 'rentals':
        return <RentalsPage />;
      case 'reports':
        return <ReportsPage />;
      case 'settings':
        return <SettingsPage />;
      default:
        return <DashboardPage />;
    }
  };

  return (
    <div className="min-h-screen bg-[#F1F0E8] text-[#20251F]">
      <InfinityPreloader visible={isLoading} />
      <Sidebar
        mobileOpen={mobileSidebarOpen}
        onCloseMobile={() => setMobileSidebarOpen(false)}
      />
      <TopNav onOpenMobileSidebar={() => setMobileSidebarOpen(true)} />
      <div className="lg:pl-64">
        <main className="max-w-[1440px] mx-auto px-4 sm:px-6 pt-22 pb-14">
          <Suspense fallback={<InfinityPreloader visible={true} />}>
            {renderPage()}
          </Suspense>
        </main>
      </div>
      <ToastStack />
    </div>
  );
};

export default function App() {
  return (
    <CRMProvider>
      <CRMWorkspace />
    </CRMProvider>
  );
}
