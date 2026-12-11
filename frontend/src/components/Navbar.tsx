import {Link, Outlet, useLocation} from "react-router-dom";
import {useContext, useState} from "react";
import {AuthContext} from "../contexts/AuthContext";
import {NotificationContext} from "../contexts/NotificationContext";
import {useOrgLocation} from "../contexts/LocationContext";
import {OrgLocation} from "../models/OrgLocation";
import {Layout, Menu, Select, Dropdown, Avatar, Badge, Typography, Space, ConfigProvider, message} from "antd";
import {UserOutlined, LogoutOutlined, ProfileOutlined, SettingOutlined, BellOutlined} from "@ant-design/icons";
import type {MenuProps} from "antd";
import {useIsOrgAdmin} from "../hooks/useIsOrgAdmin";

const {Header, Content} = Layout;
const {Option} = Select;

export function Navbar() {
    const {user, logout} = useContext(AuthContext);
    const {unreadMessageCount, pushPermission, enablePushNotifications} = useContext(NotificationContext);
    const {selectedLocation, setSelectedLocation} = useOrgLocation();
    const location = useLocation();
    const [messageApi, messageHolder] = message.useMessage();
    const [enablingPush, setEnablingPush] = useState(false);
    const isOrgAdmin = useIsOrgAdmin();

    const orgs = user?.organizations || [];

    const handleLocationChange = (locationId: number) => {
        for (const org of orgs) {
            const found = org.allowed_locations.find((loc) => loc.id === locationId);
            if (found) {
                const orgLocation: OrgLocation = {
                    organization: org.organization,
                    location: found,
                };
                setSelectedLocation(orgLocation);
                break;
            }
        }
    };

    const handleEnablePush = async () => {
        if (enablingPush) {
            return;
        }
        setEnablingPush(true);
        try {
            const result = await enablePushNotifications();
            switch (result) {
                case "enabled":
                    messageApi.success("Notifications are enabled on this browser.");
                    break;
                case "denied":
                    messageApi.warning(
                        "Notifications are blocked. Allow them for this site in your browser settings.",
                    );
                    break;
                case "dismissed":
                    messageApi.info("Notifications were not enabled.");
                    break;
                case "unsupported":
                    messageApi.warning("This browser does not support push notifications.");
                    break;
                case "not-configured":
                    messageApi.warning("Push notifications are not set up for this site.");
                    break;
                case "signed-out":
                    break;
                default:
                    messageApi.error("Could not enable notifications. Please try again.");
            }
        } finally {
            setEnablingPush(false);
        }
    };

    const pushMenuItems: NonNullable<MenuProps["items"]> =
        pushPermission === "default"
            ? [
                {
                    key: "enable-push",
                    icon: <BellOutlined/>,
                    label: "Enable notifications",
                    disabled: enablingPush,
                    onClick: () => {
                        void handleEnablePush();
                    },
                },
            ]
            : pushPermission === "denied"
                ? [
                    {
                        key: "push-blocked",
                        icon: <BellOutlined/>,
                        label: "Notifications blocked",
                        onClick: () => {
                            messageApi.info(
                                "Notifications are blocked for this site. Allow them in your browser's site settings, then reload.",
                                6,
                            );
                        },
                    },
                ]
                : pushPermission === "unsupported"
                    ? [
                        {
                            key: "push-unsupported",
                            icon: <BellOutlined/>,
                            label: "Notifications not supported",
                            disabled: true,
                        },
                    ]
                    : [];

    const profileMenuItems: MenuProps["items"] = [
        {
            key: "username",
            label: (
                <Typography.Text strong>
                    Logged in: {user?.username}
                </Typography.Text>
            ),
            disabled: true,
        },
        {type: "divider"},
        {
            key: "profile",
            icon: <ProfileOutlined/>,
            label: <Link to="/profile">Profile</Link>,
        },
        ...(isOrgAdmin
            ? [{
                key: "admin",
                icon: <SettingOutlined/>,
                label: <Link to="/admin">Admin</Link>,
            }]
            : []),
        ...pushMenuItems,
        {type: "divider"},
        {
            key: "logout",
            icon: <LogoutOutlined/>,
            danger: true,
            label: "Logout",
            onClick: () => {
                void logout();
            },
        },
    ];

    return (
        <ConfigProvider
            theme={{
                components: {
                    Menu: {
                        itemSelectedColor: "red",
                        horizontalItemSelectedColor: "red",
                        itemSelectedBg: "transparent",
                        itemHoverColor: "red",
                    },
                },
            }}
        >
            {messageHolder}
            <Layout style={{minHeight: "100vh"}}>
                <Header
                    style={{
                        background: "#fff",
                        padding: "0 24px",
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        boxShadow: "0 1px 4px rgba(0,21,41,.08)",
                        borderBottom: "1px solid #f0f0f0",
                    }}
                >
                    <Space size="large" align="center">
                        <Link
                            to="/"
                            style={{fontSize: 18, fontWeight: 600, color: "#000"}}
                        >
                            RapidConsult
                        </Link>

                        {user && orgs.length > 0 && (
                            <Select
                                style={{width: 260}}
                                placeholder="Select Location"
                                value={selectedLocation?.location?.id || undefined}
                                onChange={handleLocationChange}
                                optionLabelProp="label"
                            >
                                {orgs.map((org) =>
                                    org.allowed_locations.map((loc) => (
                                        <Option
                                            key={loc.id}
                                            value={loc.id}
                                            label={loc.name}
                                        >
                                            <div>
                                                <div style={{fontWeight: 500}}>
                                                    {loc.name}
                                                </div>
                                                <div
                                                    style={{
                                                        fontSize: 12,
                                                        color: "#999",
                                                    }}
                                                >
                                                    {org.organization.name}
                                                </div>
                                            </div>
                                        </Option>
                                    ))
                                )}
                            </Select>
                        )}
                    </Space>

                    <Menu
                        mode="horizontal"
                        selectedKeys={[location.pathname]}
                        style={{
                            flex: 1,
                            justifyContent: "center",
                            borderBottom: "none",
                        }}
                    >
                        {user && (
                            <>
                                <Menu.Item key="/consults">
                                    <Link to="/consults">Consults</Link>
                                </Menu.Item>
                                <Menu.Item key="/schedules">
                                    <Link to="/schedules">Schedules</Link>
                                </Menu.Item>
                                <Menu.Item key="/oncall">
                                    <Link to="/oncall">On-Call</Link>
                                </Menu.Item>
                                <Menu.Item key="/">
                                    <Link to="/">
                                        Messages{" "}
                                        {unreadMessageCount > 0 && (
                                            <Badge
                                                count={unreadMessageCount}
                                                overflowCount={99}
                                                style={{marginLeft: 6}}
                                            />
                                        )}
                                    </Link>
                                </Menu.Item>
                                <Menu.Item key="/contacts">
                                    <Link to="/contacts">Contacts</Link>
                                </Menu.Item>
                            </>
                        )}
                        {!user && (
                            <Menu.Item key="/login">
                                <Link to="/login">Login</Link>
                            </Menu.Item>
                        )}
                    </Menu>

                    {user && (
                        <Dropdown
                            menu={{items: profileMenuItems}}
                            placement="bottomRight"
                            arrow
                        >
                            <Avatar
                                src={user.profile_picture || "/doctor-default.png"}
                                icon={!user.profile_picture && <UserOutlined/>}
                                style={{cursor: "pointer"}}
                            />
                        </Dropdown>
                    )}
                </Header>

                <Content style={{background: "#fff"}}>
                    <Outlet/>
                </Content>
            </Layout>
        </ConfigProvider>
    );
}
