import {Form, Input, Button, Typography, Alert, Card, Row, Col} from 'antd';
import {useFormik} from 'formik';
import {useContext, useEffect, useState} from 'react';
import {useNavigate} from 'react-router-dom';
import {AuthContext} from '../contexts/AuthContext';
import {NotificationContext} from '../contexts/NotificationContext';
import {requestPushPermission} from '../services/pushNotifications';

const {Title} = Typography;

export function Login() {
    const navigate = useNavigate();
    const [error, setError] = useState<string | null>(null);
    const {user, login} = useContext(AuthContext);
    const {enablePushNotifications} = useContext(NotificationContext);

    const formik = useFormik({
        initialValues: {
            username: '',
            password: '',
        },
        onSubmit: async (values, {setSubmitting}) => {
            setError(null);
            setSubmitting(true);
            // Ask now, while we are still inside the submit gesture: browsers
            // drop permission requests made after an await. Resolves at once
            // (no prompt) if already decided or push is not configured.
            const permissionRequest = requestPushPermission();
            try {
                const {username, password} = values;
                const res = await login(username, password);

                if (res?.error || res?.data?.detail) {
                    setError(res.data?.detail || 'Invalid username or password');
                } else {
                    // The session is stored by now, so registration can use it
                    // as soon as the user has answered the prompt.
                    void permissionRequest.then((permission) => {
                        if (permission === 'granted') {
                            return enablePushNotifications();
                        }
                    });
                    navigate('/');
                }
            } catch (err) {
                console.error('Login error:', err);
                setError('Something went wrong. Please try again later.');
            } finally {
                setSubmitting(false);
            }
        },
    });

    useEffect(() => {
        if (user) {
            navigate('/');
        }
    }, [user, navigate]);

    return (
        <Row justify="center" align="middle" style={{minHeight: '60vh'}}>
            <Col xs={22} sm={16} md={10} lg={8}>
                <Card bordered className="shadow-md">
                    <Title level={2} className="text-center">
                        Rapidconsult
                    </Title>

                    {error && (
                        <Alert
                            message="Login Failed"
                            description={error}
                            type="error"
                            showIcon
                            style={{marginBottom: 16}}
                        />
                    )}

                    <Form layout="vertical" onFinish={formik.handleSubmit}>
                        <Form.Item
                            label="Username"
                            required
                            validateStatus={error ? 'error' : ''}
                        >
                            <Input
                                name="username"
                                value={formik.values.username}
                                onChange={formik.handleChange}
                                placeholder="Enter your username"
                                disabled={formik.isSubmitting}
                            />
                        </Form.Item>

                        <Form.Item
                            label="Password"
                            required
                            validateStatus={error ? 'error' : ''}
                        >
                            <Input.Password
                                name="password"
                                value={formik.values.password}
                                onChange={formik.handleChange}
                                placeholder="Enter your password"
                                disabled={formik.isSubmitting}
                            />
                        </Form.Item>

                        <Form.Item>
                            <Button
                                type="primary"
                                htmlType="submit"
                                block
                                loading={formik.isSubmitting}
                            >
                                {formik.isSubmitting ? 'Signing in...' : 'Sign in'}
                            </Button>
                        </Form.Item>
                    </Form>
                </Card>
            </Col>
        </Row>
    );
}
